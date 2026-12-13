"""山西地电用电查询 - 数据协调器"""
from __future__ import annotations

import logging
from datetime import datetime, timedelta
from typing import Any

from homeassistant.core import HomeAssistant
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator, UpdateFailed

from .api import SxgjdlApiClient, SxgjdlApiError
from .const import DOMAIN

_LOGGER = logging.getLogger(__name__)

MONTH_NAMES = {
    1: "一月", 2: "二月", 3: "三月", 4: "四月",
    5: "五月", 6: "六月", 7: "七月", 8: "八月",
    9: "九月", 10: "十月", 11: "十一月", 12: "十二月",
}


def _to_float(value: Any) -> float | None:
    """安全转换为浮点数，空值或非法值返回 None"""
    if value is None or value == "":
        return None
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


class SxgjdlDataCoordinator(DataUpdateCoordinator):
    """统一数据更新协调器，汇总所有接口数据"""

    def __init__(
        self,
        hass: HomeAssistant,
        client: SxgjdlApiClient,
        scan_interval: int,
    ) -> None:
        super().__init__(
            hass,
            _LOGGER,
            name=DOMAIN,
            update_interval=timedelta(minutes=scan_interval),
        )
        self.client = client
        # 缓存上一次成功的数据，维护期间直接返回缓存
        self._last_valid_data: dict[str, Any] = {}

    async def _async_update_data(self) -> dict[str, Any]:
        """拉取所有数据并汇总，失败时返回上次有效数据"""
        now = datetime.now()
        current_year = now.year
        current_month = now.strftime("%Y%m")
        today = now.strftime("%Y%m%d")

        result: dict[str, Any] = {"current_year": current_year}
        any_success = False
        fees_from_realtime = False
        errors: list[str] = []

        # 1. 实时电费信息（余额、应收）—— 仅在配置了有效 WXSESSION 时请求
        if self.client.wx_session and not self.client.wx_session_expired:
            try:
                fees = await self.client.get_fees()
                if fees.get("flag"):
                    fee_data = fees.get("data") or {}
                    prepay_bal = _to_float(fee_data.get("prepayBal"))
                    rcv_amt = _to_float(fee_data.get("rcvAmtTotal"))
                    amt_total = _to_float(fee_data.get("amtTotal"))
                    result["prepay_bal"] = round(prepay_bal, 2) if prepay_bal is not None else 0.0
                    result["rcv_amt_total"] = round(rcv_amt, 2) if rcv_amt is not None else 0.0
                    result["amt_total"] = round(amt_total, 2) if amt_total is not None else 0.0
                    result["org_name"] = fee_data.get("orgName", "")
                    result["cons_name"] = fee_data.get("consName", "")
                    result["elec_addr"] = fee_data.get("elecAddr", "")
                    result["balance_source"] = "实时接口 (WXSESSION)"
                    fees_from_realtime = True
                    any_success = True
                else:
                    _LOGGER.warning(
                        "获取实时电费信息返回失败: code=%s, msg=%s，将使用日测算数据兜底",
                        fees.get("code"),
                        fees.get("msg"),
                    )
            except SxgjdlApiError as err:
                if err.status == 401 or "401" in str(err):
                    self.client.wx_session_expired = True
                    _LOGGER.warning(
                        "获取实时电费信息失败（HTTP 401）：WXSESSION 已过期，"
                        "已自动切换为日测算数据计算余额，后续轮询将跳过实时接口"
                    )
                else:
                    errors.append(f"getFees: {err}")
                    _LOGGER.warning("获取实时电费信息失败: %s", err)

        # 2. 年度月度汇总（本年）
        try:
            record = await self.client.get_record_list(current_year)
            if record.get("flag"):
                rec_data = record.get("data", {})
                record_list = rec_data.get("recordList", [])
                cons_detail = rec_data.get("consDetail", {})

                result["year_total_usage"] = cons_detail.get("maxPq", 0)
                result["year_total_amt"] = cons_detail.get("amtTotal", 0.0)
                result["cons_name"] = result.get("cons_name") or cons_detail.get("consName", "")
                result["elec_addr"] = result.get("elec_addr") or cons_detail.get("elecAddr", "")

                cur_month_num = now.month
                last_month_num = cur_month_num - 1 if cur_month_num > 1 else 12

                for rec in record_list:
                    m = rec.get("month", 0)
                    if m == cur_month_num:
                        result["month_usage"] = rec.get("thisPq", 0)
                        result["month_amt"] = rec.get("prices", 0.0)
                    elif m == last_month_num:
                        result["last_month_usage"] = rec.get("thisPq", 0)
                        result["last_month_amt"] = rec.get("prices", 0.0)

                # 1月份时上月是去年12月，需要额外查上一年数据
                if cur_month_num == 1 and "last_month_usage" not in result:
                    try:
                        last_year_rec = await self.client.get_record_list(current_year - 1)
                        if last_year_rec.get("flag"):
                            for rec in last_year_rec.get("data", {}).get("recordList", []):
                                if rec.get("month") == 12:
                                    result["last_month_usage"] = rec.get("thisPq", 0)
                                    result["last_month_amt"] = rec.get("prices", 0.0)
                                    break
                    except SxgjdlApiError as err:
                        _LOGGER.warning("获取上年12月数据失败: %s", err)

                for rec in record_list:
                    m = rec.get("month", 0)
                    if 1 <= m <= 12:
                        result[f"monthly_usage_{m:02d}"] = rec.get("thisPq", 0)
                        result[f"monthly_amt_{m:02d}"] = rec.get("prices", 0.0)

                monthly_summary = {
                    "year": current_year,
                    "months": [
                        {
                            "month": rec.get("month"),
                            "name": MONTH_NAMES.get(rec.get("month", 0), ""),
                            "usage_kwh": rec.get("thisPq", 0),
                            "amount_yuan": rec.get("prices", 0.0),
                        }
                        for rec in record_list
                        if rec.get("month", 0) > 0
                    ],
                }
                result["monthly_summary"] = monthly_summary
                result["record_list"] = record_list
                any_success = True
        except SxgjdlApiError as err:
            errors.append(f"getRecordList: {err}")
            _LOGGER.warning("获取年度用电记录失败: %s", err)

        # 3. 月度每日用电（本月；月初尚未出当月测算数据时回退查上月以获取昨日电量与最新测算余额）
        try:
            days_data = await self.client.get_days_of_month(current_month)
            if days_data.get("flag"):
                daily_list = days_data.get("data") or []
                result["daily_list"] = daily_list

                lookup_list = daily_list
                if not lookup_list:
                    prev_month = (now.replace(day=1) - timedelta(days=1)).strftime("%Y%m")
                    try:
                        prev_days_data = await self.client.get_days_of_month(prev_month)
                        if prev_days_data.get("flag"):
                            lookup_list = prev_days_data.get("data") or []
                    except SxgjdlApiError as err:
                        _LOGGER.debug("月初回退获取上月每日测算数据失败: %s", err)

                # 昨日数据（服务器通常次日早上才上传前一天的数据）
                today_entry = None
                latest_entry = None
                for entry in lookup_list:
                    if entry.get("ymd") == today:
                        today_entry = entry
                    # 取 ymd 最大的有效条目，不依赖列表顺序
                    if entry.get("dayEstiPq") is not None:
                        if latest_entry is None or entry.get("ymd", "") > latest_entry.get("ymd", ""):
                            latest_entry = entry

                active = today_entry or latest_entry
                if active:
                    # key 保持 today_* 不变（避免破坏兼容性），传感器名称为"昨日"
                    result["today_usage"] = active.get("dayEstiPq") or 0
                    result["last_mr_date"] = active.get("lastMrDate", "")
                    result["esti_date"] = active.get("estiDate", "")
                    result["cons_name"] = result.get("cons_name") or active.get("consName", "")

                    # 提取测算实时余额（actAmt = 预付余额 - 当期累计测算电费 estiAmt）
                    act_amt = _to_float(active.get("actAmt"))
                    esti_amt = _to_float(active.get("estiAmt"))
                    if act_amt is not None:
                        result["act_bal"] = round(act_amt, 2)
                    # 未配置 WXSESSION 或已过期时，利用 actAmt + estiAmt 精确反算账面预付余额
                    if not fees_from_realtime and act_amt is not None and esti_amt is not None:
                        result["prepay_bal"] = round(act_amt + esti_amt, 2)
                        result["balance_source"] = f"日测算反算 ({active.get('ymd', '')})"

                # 本月预估用电量 = 累加当月每日 dayEstiPq（独立于 active，过滤跨月数据）
                month_total_usage = 0.0
                for day_entry in daily_list:
                    ymd = day_entry.get("ymd", "")
                    if ymd and len(ymd) >= 6 and ymd[:6] == current_month:
                        day_pq = _to_float(day_entry.get("dayEstiPq"))
                        if day_pq is not None and day_pq > 0:
                            month_total_usage += day_pq
                result["month_esti_usage"] = round(month_total_usage, 2)
                any_success = True
            else:
                _LOGGER.warning(
                    "获取月度每日用电返回失败: code=%s, msg=%s",
                    days_data.get("code"),
                    days_data.get("msg"),
                )
        except SxgjdlApiError as err:
            errors.append(f"getDaysOfMonth: {err}")
            _LOGGER.warning("获取月度每日用电失败: %s", err)

        # 4. 今日分时数据
        try:
            day_only = await self.client.get_days_only_data(today)
            if day_only.get("flag"):
                d = day_only.get("data") or {}
                result["today_total_pq"] = d.get("totalPq")
                result["today_peak_pq"] = d.get("peakPq")
                result["today_flat_pq"] = d.get("flatPq")
                result["today_valley_pq"] = d.get("valleyPq")
                result["today_day_total_pq"] = d.get("dayTotalPq")
                any_success = True
        except SxgjdlApiError as err:
            errors.append(f"getDaysOnly: {err}")
            _LOGGER.warning("获取今日分时用电失败: %s", err)

        # 5. 当年账单明细（1月份尚未出当年账单时自动回退查上一年，确保当前电价不丢失）
        try:
            bill = await self.client.get_list_by_year(current_year)
            bill_data = bill.get("data") or []
            if not bill_data:
                try:
                    prev_bill = await self.client.get_list_by_year(current_year - 1)
                    bill_data = prev_bill.get("data") or []
                except SxgjdlApiError as err:
                    _LOGGER.debug("回退获取上年账单明细失败: %s", err)

            if bill_data:
                latest_bill = bill_data[0]
                pay_details = latest_bill.get("payDetailList") or []
                if pay_details:
                    kwh_prc = _to_float(pay_details[0].get("kwhPrc"))
                    if kwh_prc is not None:
                        result["unit_price"] = kwh_prc
                    result["price_name"] = pay_details[0].get("prcName", "")
                result["org_name"] = result.get("org_name") or latest_bill.get("orgName", "")
                result["cons_name"] = result.get("cons_name") or latest_bill.get("consName", "")
                result["elec_addr"] = result.get("elec_addr") or latest_bill.get("elecAddr", "")
                result["latest_bill_ym"] = latest_bill.get("rcvblYm", "")
                result["latest_bill_amt"] = latest_bill.get("rcvblAmt", 0.0)
                result["latest_bill_pq"] = latest_bill.get("tPq", 0)
                result["bill_list"] = bill_data

                # 未走实时电费接口时，从账单列表中汇总未结清账单（settleFlag != "03"）作为应收电费兜底
                if not fees_from_realtime and "rcv_amt_total" not in result:
                    unpaid_amt = sum(
                        (_to_float(b.get("rcvblAmt")) or 0.0)
                        + (_to_float(b.get("rcvblPenalty")) or 0.0)
                        for b in bill_data
                        if b.get("settleFlag") not in (None, "", "03")
                    )
                    result["rcv_amt_total"] = round(unpaid_amt, 2)

                any_success = True
        except SxgjdlApiError as err:
            errors.append(f"getListByYear: {err}")
            _LOGGER.warning("获取账单明细失败: %s", err)

        # 昨日电费 & 本月预估电费：优先用 用电量 × 当前电价 计算；首次若未拿到电价则用日测算字段兜底
        unit_price = result.get("unit_price") or self._last_valid_data.get("unit_price", 0)
        if unit_price:
            if result.get("today_usage", 0) > 0:
                result["today_amt"] = round(result["today_usage"] * unit_price, 4)
                _LOGGER.debug(
                    "昨日电费: %.4f kWh × %.4f 元/kWh = %.4f 元",
                    result["today_usage"], unit_price, result["today_amt"],
                )
            if result.get("month_esti_usage", 0) > 0:
                result["month_esti_amt"] = round(result["month_esti_usage"] * unit_price, 4)
        else:
            daily_list_cur = result.get("daily_list") or []
            if daily_list_cur:
                last_cur = daily_list_cur[-1]
                fallback_day_amt = _to_float(last_cur.get("dayEstiAmt"))
                fallback_month_amt = _to_float(last_cur.get("estiAmt"))
                if fallback_day_amt is not None:
                    result["today_amt"] = round(fallback_day_amt, 2)
                if fallback_month_amt is not None and str(last_cur.get("lastMrDate", ""))[:6] == current_month:
                    result["month_esti_amt"] = round(fallback_month_amt, 2)

        # 无数据时兜底为 0，避免传感器显示"未知"
        if "today_amt" not in result and "today_amt" not in self._last_valid_data:
            result["today_amt"] = 0
        if "month_esti_amt" not in result and "month_esti_amt" not in self._last_valid_data:
            result["month_esti_amt"] = 0
        if "rcv_amt_total" not in result and "rcv_amt_total" not in self._last_valid_data:
            result["rcv_amt_total"] = 0.0

        # ------------------------------------------------------------------ #
        # 缓存逻辑：有新数据则更新缓存；全部失败则用缓存，避免传感器变"未知"  #
        # ------------------------------------------------------------------ #
        if any_success and result:
            # 用新数据更新缓存（只覆盖本次成功拿到的 key）
            self._last_valid_data.update(result)
            # 记录上次成功更新时间
            self._last_valid_data["_last_updated"] = now.strftime("%Y-%m-%d %H:%M:%S")
            _LOGGER.debug("数据更新成功，已刷新缓存")
            return dict(self._last_valid_data)

        if self._last_valid_data:
            # 全部接口失败，返回缓存数据，并记录最近一次错误原因
            err_summary = "; ".join(errors) if errors else "接口返回 flag=false，请检查 openId 或服务器状态"
            _LOGGER.warning("所有接口请求失败，使用缓存数据: %s", err_summary)
            cached = dict(self._last_valid_data)
            cached["_using_cache"] = True
            cached["_cache_reason"] = err_summary
            return cached

        # 首次启动就全部失败，才真正抛出异常
        raise UpdateFailed("所有接口均无法获取数据，请检查户号或网络连接")

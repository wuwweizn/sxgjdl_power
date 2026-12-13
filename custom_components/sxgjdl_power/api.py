"""山西地电用电查询 - API 客户端"""
from __future__ import annotations

import asyncio
import logging
from datetime import datetime
from typing import Any

import aiohttp

from .const import (
    BASE_URL,
    API_FEES,
    API_CONS_INFO,
    API_RECORD_LIST,
    API_LIST_BY_YEAR,
    API_DAYS_OF_MONTH,
    API_DAYS_ONLY,
)

_LOGGER = logging.getLogger(__name__)

HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 (KHTML, like Gecko) "
        "Chrome/144.0.0.0 Safari/537.36 NetType/WIFI "
        "MicroMessenger/7.0.20.1781(0x6700143B) "
        "WindowsWechat(0x63090a13) UnifiedPCWindowsWechat(0xf254200d) "
        "XWEB/26073 Flue"
    ),
    "Accept": "*/*",
    "X-Requested-With": "XMLHttpRequest",
    "Content-Type": "application/json;charset=UTF-8",
    "Accept-Language": "zh-CN,zh;q=0.9",
}


class SxgjdlApiError(Exception):
    """API 调用异常"""

    def __init__(self, message: str, status: int | None = None) -> None:
        super().__init__(message)
        self.status = status


def _normalize_wx_session(value: str) -> str:
    """兼容直接填值或粘贴 'WXSESSION=xxx' 的格式"""
    v = (value or "").strip()
    if v.upper().startswith("WXSESSION="):
        v = v.split("=", 1)[1].strip()
    if ";" in v:
        v = v.split(";", 1)[0].strip()
    return v


class SxgjdlApiClient:
    """山西地电 API 客户端"""

    def __init__(
        self,
        cons_no: str,
        org_no: str,
        open_id: str = "",
        wx_session: str = "",
        session: aiohttp.ClientSession | None = None,
    ) -> None:
        self.cons_no = cons_no
        self.org_no = org_no
        self.open_id = open_id
        self.wx_session = _normalize_wx_session(wx_session)
        self.wx_session_expired = False
        self._session = session
        self._own_session = session is None

    async def _get_session(self) -> aiohttp.ClientSession:
        if self._session is None or self._session.closed:
            # 使用 DummyCookieJar 避免会话自动缓存/污染其他无需 Cookie 的接口
            self._session = aiohttp.ClientSession(
                headers=HEADERS,
                cookie_jar=aiohttp.DummyCookieJar(),
            )
        return self._session

    async def close(self) -> None:
        if self._own_session and self._session and not self._session.closed:
            await self._session.close()

    async def _get(
        self,
        path: str,
        params: dict,
        *,
        use_wx_session: bool = False,
    ) -> dict:
        """发起 GET 请求并返回解析后的 JSON。

        注意：服务端网关会对携带了过期 WXSESSION 的任何接口直接拦截返回 HTTP 401，
        因此默认绝不携带 WXSESSION，仅在明确需要它的接口（如 getFeesByConsNo）按需携带。
        """
        url = BASE_URL + path
        req_params = dict(params)
        if self.open_id and "openId" not in req_params:
            req_params["openId"] = self.open_id
        req_headers = (
            {"Cookie": f"WXSESSION={self.wx_session}"}
            if (use_wx_session and self.wx_session and not self.wx_session_expired)
            else None
        )
        session = await self._get_session()
        last_err: Exception | None = None
        for attempt in range(2):
            try:
                async with session.get(
                    url,
                    params=req_params,
                    headers=req_headers,
                    timeout=aiohttp.ClientTimeout(total=15),
                ) as resp:
                    resp.raise_for_status()
                    data = await resp.json(content_type=None)
                    _LOGGER.debug("GET %s params=%s -> %s", path, req_params, data)
                    return data
            except aiohttp.ClientResponseError as err:
                # HTTP 状态码错误（如 401/403/404）直接抛出，不重复请求
                raise SxgjdlApiError(
                    f"HTTP 错误 {err.status}: {err.message}",
                    status=err.status,
                ) from err
            except aiohttp.ClientConnectorError as err:
                last_err = SxgjdlApiError(f"无法连接到服务器: {err}")
            except Exception as err:
                last_err = SxgjdlApiError(f"请求异常: {err}")

            if attempt == 0:
                await asyncio.sleep(0.6)

        assert last_err is not None
        raise last_err

    # ------------------------------------------------------------------ #
    #  公开接口                                                             #
    # ------------------------------------------------------------------ #

    async def get_fees(self) -> dict:
        """获取实时电费信息（余额、应收金额等），仅该接口需要携带有效 WXSESSION"""
        params: dict[str, Any] = {"consNo": self.cons_no}
        if self.open_id:
            params["openId"] = self.open_id
        return await self._get(API_FEES, params, use_wx_session=True)

    async def get_cons_info(self) -> dict:
        """获取用户基本信息（户名、地址等）"""
        params = {"consNo": self.cons_no}
        return await self._get(API_CONS_INFO, params)

    async def get_record_list(self, year: int | None = None) -> dict:
        """获取指定年度每月用电量及电费汇总"""
        if year is None:
            year = datetime.now().year
        params = {
            "consNo": self.cons_no,
            "orgNo": self.org_no,
            "year": str(year),
        }
        return await self._get(API_RECORD_LIST, params)

    async def get_list_by_year(self, year: int | None = None) -> dict:
        """获取指定年度账单明细（含阶梯电价）"""
        if year is None:
            year = datetime.now().year
        bgn_ym = f"{year}01"
        end_ym = f"{year}12"
        params = {
            "consNo": self.cons_no,
            "orgNo": self.org_no,
            "bgnYm": bgn_ym,
            "endYm": end_ym,
        }
        return await self._get(API_LIST_BY_YEAR, params)

    async def get_days_of_month(self, year_month: str | None = None) -> dict:
        """获取指定月份每日用电量及预估电费，格式 YYYYMM"""
        if year_month is None:
            year_month = datetime.now().strftime("%Y%m")
        params = {
            "consNo": self.cons_no,
            "date": year_month,
        }
        return await self._get(API_DAYS_OF_MONTH, params)

    async def get_days_only_data(self, date: str | None = None) -> dict:
        """获取指定日期分时用电（峰/平/谷），格式 YYYYMMDD"""
        if date is None:
            date = datetime.now().strftime("%Y%m%d")
        params = {
            "consNo": self.cons_no,
            "date": date,
        }
        return await self._get(API_DAYS_ONLY, params)

    async def validate_connection(self) -> bool:
        """验证户号和 openId 是否有效（网络/解析异常向上抛出）"""
        data = await self.get_cons_info()
        if data.get("flag") is True:
            return True
        _LOGGER.warning(
            "户号或 openId 校验失败: consNo=%s, msg=%s",
            self.cons_no,
            data.get("msg"),
        )
        return False

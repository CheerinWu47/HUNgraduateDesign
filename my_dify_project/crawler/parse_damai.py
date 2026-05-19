from __future__ import annotations

import copy
import json
import re
from pathlib import Path
from typing import Any, Optional

import pandas as pd
import requests

_OUTPUT_DIR = Path(__file__).resolve().parent

# 场馆名称 -> 交通信息（与手工整理表一致）
VENUE_TRANSPORT_MAP = {
    "宝能广州国际体育演艺中心": {
        "推荐地铁站": "6号线 萝岗站",
        "出口与步行": "C出口，步行约50米直达场馆A口",
        "附近公交线路": "演艺中心北门/南门站：B24、506、508快线、534、573、575、944、夜51等",
    },
    "广州中山纪念堂": {
        "推荐地铁站": "2号线 纪念堂站",
        "出口与步行": "D1/D2出口，步行约300米",
        "附近公交线路": "中山纪念堂(市总工会)站：56路、74路、85路、209路等",
    },
    "广州天河体育中心体育馆/体育场": {
        "推荐地铁站": "1号线/3号线 体育西路站\n或 1号线 体育中心站",
        "出口与步行": "体育西路站C口，步行约290米\n体育中心站D2口，步行约580米",
        "附近公交线路": "BRT体育中心站 (B1、B2、B3等)；\n体育中心东门站 (11路、45路等)",
    },
    "广东省奥林匹克体育中心体育场": {
        "推荐地铁站": "4号线/21号线 黄村站",
        "出口与步行": "多个出口，步行约5-10分钟",
        "附近公交线路": "奥林匹克体育中心总站/西门站",
    },
    "广州大学城体育中心体育场": {
        "推荐地铁站": "4号线/7号线 大学城南站",
        "出口与步行": "约1公里，建议骑行或打车",
        "附近公交线路": "内环东路/体育中心西门站",
    },
    "广州亚运城综合体育馆": {
        "推荐地铁站": "4号线 海傍站",
        "出口与步行": "约1.2公里，建议骑行或打车",
        "附近公交线路": "亚运城站",
    },
    "大湾区文化体育中心体育场": {
        "推荐地铁站": "9号线 花都广场站",
        "出口与步行": "距离较远，建议打车接驳",
        "附近公交线路": "花都广场/区政府站",
    },
    "广州体育馆1号馆": {
        "推荐地铁站": "2号线 白云公园站",
        "出口与步行": "C出口，步行约400米",
        "附近公交线路": "广州体育馆/白云国际会议中心站",
    },
    "音乐唐人馆": {
        "推荐地铁站": "1号线/8号线 陈家祠站",
        "出口与步行": "A出口，步行约100米",
        "附近公交线路": "陈家祠②站：88、104、107、128、193、204、233、250路等",
    },
    "MAO Livehouse广州(太古仓店)": {
        "推荐地铁站": "8号线/广佛线 沙园站",
        "出口与步行": "A出口，步行约15分钟",
        "附近公交线路": "太古仓站 (303、489、963、989、995路)；\n金沙路站 (16、31、243、813路等)",
    },
    "MAO Livehouse广州中大店(一号馆/二号馆)": {
        "推荐地铁站": "8号线 中大站",
        "出口与步行": "B出口，步行约500米",
        "附近公交线路": "中山大学站/康乐村站：14、88、182、226路等",
    },
    "MAO Livehouse广州(永庆坊店)": {
        "推荐地铁站": "1号线/6号线 黄沙站",
        "出口与步行": "B出口，步行约400米",
        "附近公交线路": "恩宁路/永庆坊站",
    },
    "太空间livehouse": {
        "推荐地铁站": "8号线 沙园站",
        "出口与步行": "A出口，步行约10分钟",
        "附近公交线路": "金沙路/凤凰新村站",
    },
    "声音共和Livehouse / 昨日馆": {
        "推荐地铁站": "3号线/8号线 客村站",
        "出口与步行": "距离较远，建议打车 (位于海珠同创汇内)",
        "附近公交线路": "海珠同创汇/大塘西(总站)",
    },
    "大麦66LIVEHOUSE广州": {
        "推荐地铁站": "2号线/5号线 广州火车站",
        "出口与步行": "距离较远，建议打车 (位于流花展贸中心内)",
        "附近公交线路": "流花公园/交易会站",
    },
    "广州媒棚LIVE": {
        "推荐地铁站": "8号线 磨碟沙站",
        "出口与步行": "或 海珠有轨电车1号线 琶醍站",
        "附近公交线路": "琶醍站 (777、138、293路等)",
    },
    "SDlivehouse / SD北场馆": {
        "推荐地铁站": "2号线 洛溪站",
        "出口与步行": "A出口，步行约15分钟",
        "附近公交线路": "洛溪新城/吉祥道站",
    },
    "中央车站展演中心": {
        "推荐地铁站": "5号线 潭村站",
        "出口与步行": "D出口，步行约500米",
        "附近公交线路": "马场路南/珠江新城总站",
    },
    "广州疆进酒·OMNI SPACE (1/2号馆)": {
        "推荐地铁站": "2号线 白云文化广场站",
        "出口与步行": "或 12号线 小金钟站",
        "附近公交线路": "白云国际会议中心站",
    },
    "池沼 CHIZHAO LIVEHOUSE": {
        "推荐地铁站": "6号线 北京路站",
        "出口与步行": "A出口，步行约500米",
        "附近公交线路": "大南路/教育南路站",
    },
    "CH8蛙厂演艺中心(大学城店)": {
        "推荐地铁站": "4号线/7号线 大学城北站",
        "出口与步行": "约1公里，建议骑行或打车",
        "附近公交线路": "综合商业北区/内环西路站",
    },
    "广州 久米空间 Livehouse": {
        "推荐地铁站": "3号线/6号线 燕塘站",
        "出口与步行": "约600米，步行约8分钟",
        "附近公交线路": "燕塘企业/武警医院站",
    },
    "光芒enlightening": {
        "推荐地铁站": "5号线 五羊邨站",
        "出口与步行": "或 3号线 珠江新城站",
        "附近公交线路": "花城大道/华穗路站",
    },
    "另一个美术馆": {
        "推荐地铁站": "2号线 黄边站",
        "出口与步行": "约1公里，建议骑行或打车",
        "附近公交线路": "黄边北路/时代玫瑰园站",
    },
    "广州青深民谣现场(珠影店)": {
        "推荐地铁站": "3号线/8号线 客村站",
        "出口与步行": "D出口，步行约200米 (珠影星光城内)",
        "附近公交线路": "珠影/赤岗东站",
    },
    "NO.W屋面艺术中心": {
        "推荐地铁站": "3号线 大塘站",
        "出口与步行": "或 11号线 上涌站",
        "附近公交线路": "广州大道南/聚德西路口站",
    },
    "游声场FreeField": {
        "推荐地铁站": "1号线 农讲所站",
        "出口与步行": "C出口，步行约400米",
        "附近公交线路": "中山五路/仓边路站",
    },
}


def _normalize_venue_name(name: str) -> str:
    if not name:
        return ""
    s = name.strip()
    s = s.replace("（", "(").replace("）", ")")
    s = re.sub(r"\s+", " ", s)
    return s


def lookup_venue_transport(venue: str) -> Optional[dict[str, Any]]:
    v = _normalize_venue_name(venue or "")
    if not v:
        return None
    if v in VENUE_TRANSPORT_MAP:
        return copy.deepcopy(VENUE_TRANSPORT_MAP[v])
    for key in sorted(VENUE_TRANSPORT_MAP.keys(), key=len, reverse=True):
        if key in v:
            return copy.deepcopy(VENUE_TRANSPORT_MAP[key])
    return None


def crawl(url):
    headers = {
        "cookie": "cna=WyluIpQ6pGoCAXf3B4tVWl07; XSRF-TOKEN=22b13679-223a-4758-ab9a-e5b87a1bc653; xlly_s=1; _samesite_flag_=true; cookie2=135073564a8f2f655efe37f17e23d2f1; t=05b37831258344bc17a785761879a90f; _tb_token_=e53de34ee7ee3; _hvn_login=18; sgcookie=E100ZizqPBQ%2FqbMrpkRfgm%2FwjBxDjpLkyZOKYrYUk1kJEy1SMb3bon2TmUeYLIUo0dvygtZcgcBPTw8ZN8jnGNpjYWn%2BrQoxlVQEyID1wApiXw0%3D; munb=2219649211936; csg=b28c1690; damai.cn_nickName=%E9%BA%A6%E5%AD%90aIl2D; damai.cn_user=MN3zJdXAJKf765bsS+XtUtJdHpifIRKHVYv/axyo2g/3JqC1N5JcyX+nUgoPxVu1Gxb2+Rjuqig=; damai.cn_user_new=MN3zJdXAJKf765bsS%2BXtUtJdHpifIRKHVYv%2Faxyo2g%2F3JqC1N5JcyX%2BnUgoPxVu1Gxb2%2BRjuqig%3D; h5token=8ae486db483e4fe7a9aae7bc29af3237_1_1; damai_cn_user=MN3zJdXAJKf765bsS%2BXtUtJdHpifIRKHVYv%2Faxyo2g%2F3JqC1N5JcyX%2BnUgoPxVu1Gxb2%2BRjuqig%3D; loginkey=8ae486db483e4fe7a9aae7bc29af3237_1_1; user_id=592883590; mtop_partitioned_detect=1; _m_h5_tk=46537115e93b999986e2c2941a646fb2_1778043840403; _m_h5_tk_enc=86b9f9de67666a0307ab6a69aaf4675f; x5sec=7b22733b32223a2230343532353663356438326336396635222c22617365727665723b33223a22307c434f6a5736733847454f626679636744476738794d6a45354e6a51354d6a45784f544d324f7a4569436d4e6863484e736157526c646a4977302f4c666d67553d227d; isg=BPT0IdyeId2hn7WRlRTyHTpnxbJmzRi3-wmRZ45Ukn-i-ZVDtt0uRnq6fTEhAVAP; tfstk=g3TshkOEsR2s4DGtHRlUOJ-Ib5bjTXurcS1vZIUaMNQOHr92gFJ2MxbXlKJ1DFRVWtUX3I8w3ILVME_M8hzVQAbXML7jUYurzCAGmZHrUppzqW7AMqWxYGpGOWamUYur8cFdlAMy_uJKiwCcp1CYWOhCpsfPkPI9H9Idw_yOkZpxOwCVw1UO6GBp9sWdHZQvHBhCg9COkZpv9X1mGgkCtc691jCGV34XnTdOdrUbZ1sOe4XQkrLC1B6J6m4Yke11feih40mVbndlqFR-lybwNHQdGEc8ctsWDF7pWv3RxiLpp6pZgofBcILlSaNxWB_1CgLXp7zyeBOv4MTEw4b1WOKVSIPSQBT6QCYBgSEd5N-CVF_-rRB2YQTfGEDmRLOvZnIBlRsPOzWS4KEbOg4fOTlIOoqm1zbx__qt3xsOt68rOXw_mGChOTlIOoqcX6fF4XGQCof..",
        "user-agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36",
        "referer": "https://search.damai.cn/search.htm?ctl=%E6%BC%94%E5%94%B1%E4%BC%9A&order=1&cty=%E5%B9%BF%E5%B7%9E",
        "accept": "application/json, text/plain, */*",
    }
    response = requests.get(url, headers=headers, timeout=30)
    response.encoding = "utf-8"
    json_text = json.loads(response.text)
    page_data = json_text.get("pageData") or {}
    return page_data.get("resultData") or []


if __name__ == "__main__":
    inidata = pd.DataFrame(
        columns=(
            "name",
            "actors",
            "cityname",
            "showtime",
            "price_str",
            "venue",
            "venuecity",
            "verticalPic",
        )
    )
    for i in range(1, 7):
        url = (
            "https://search.damai.cn/searchajax.html?keyword=&cty=%E5%B9%BF%E5%B7%9E"
            f"&ctl=%E6%BC%94%E5%94%B1%E4%BC%9A&sctl=&tsg=0&st=&et=&order=1&pageSize=30&currPage={i}&tn="
        )
        data = pd.DataFrame(crawl(url))
        if data.empty:
            break
        data1 = data[
            ["name", "actors", "cityname", "showtime", "price_str", "venue", "venuecity", "verticalPic"]
        ]
        inidata = pd.concat([inidata, data1], ignore_index=True)

    shows = json.loads(inidata.to_json(orient="records", force_ascii=False))
    for row in shows:
        row["venue_transport"] = lookup_venue_transport(row.get("venue") or "")

    out_json = {"venue_transport_map": VENUE_TRANSPORT_MAP, "shows": shows}
    json_path = _OUTPUT_DIR / "大麦网演唱会_广州.json"
    with open(json_path, "w", encoding="utf-8") as f:
        json.dump(out_json, f, ensure_ascii=False, indent=2)

    try:
        inidata.to_excel(_OUTPUT_DIR / "大麦网演唱会_广州.xlsx", index=0)
    except PermissionError:
        print("提示：Excel 文件可能被占用，已跳过写入；JSON 已保存。")

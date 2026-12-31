import streamlit as st
from supabase import create_client


@st.cache_resource
def get_supabase_client():
    """初始化并返回 Supabase 客户端。"""
    url = st.secrets["SUPABASE_URL"]
    key = st.secrets["SUPABASE_KEY"]
    return create_client(url, key)


def load_data(invite_code):
    """根据邀请码从 Supabase 读取项目数据；不存在则返回 None。"""
    if not invite_code:
        return None
    supabase = get_supabase_client()
    res = (
        supabase.table("projects")
        .select("data")
        .eq("invite_code", invite_code)
        .execute()
    )
    if res.data:
        return res.data[0]["data"]
    return None


def save_data(data):
    """把项目字典按 invite_code 保存（存在则更新，不存在则新增）到 Supabase。"""
    supabase = get_supabase_client()
    code = data["invite_code"].strip().upper()
    data["invite_code"] = code
    supabase.table("projects").upsert(
        {
            "invite_code": code,
            "data": data,
        }
    ).execute()
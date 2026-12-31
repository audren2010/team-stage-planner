from datetime import datetime, timedelta
import streamlit as st

from engine import (
    calculate_effective_days,
    split_stages,
    brooks_law_cost,
    detect_member_overload,
    generate_markdown_report,
)
from storage import load_data, save_data, get_supabase_client

st.set_page_config(page_title="团队时间与阶段规划器", page_icon="⏱️", layout="wide")
st.title("⏱️ 团队时间与阶段规划器")
st.caption("人管事，系统管时 — 基于《人月神话》 1/3 : 1/6 : 1/2 法则与布鲁克斯法则")

# 读取本地数据
# --- 邀请码状态初始化 ---
if "active_invite_code" not in st.session_state:
    st.session_state["active_invite_code"] = ""

active_code = st.session_state["active_invite_code"]
data = load_data(active_code) if active_code else None

# --- 未进入项目：输入邀请码加入 或 创建新项目 ---
if data is None:
    col_join, col_create = st.columns(2)

    with col_join:
        st.subheader("🔑 输入邀请码加入团队")
        with st.form("join_project_form"):
            join_code = st.text_input("团队邀请码", placeholder="例如 TEAM27")
            join_submitted = st.form_submit_button("进入项目")
            if join_submitted:
                clean_code = join_code.strip().upper()
                if not clean_code:
                    st.warning("请输入邀请码。")
                else:
                    found = load_data(clean_code)
                    if found is None:
                        st.error(f"未找到邀请码 `{clean_code}` 对应的项目。")
                    else:
                        st.session_state["active_invite_code"] = clean_code
                        st.session_state["show_schedule"] = False
                        st.rerun()

    with col_create:
        st.subheader("✨ 创建新项目")
        with st.form("create_project_form"):
            project_name = st.text_input("项目名称", value="2027 竞赛冲刺")
            invite_code = st.text_input("设置项目邀请码", value="TEAM27")
            c1, c2 = st.columns(2)
            start_date = c1.date_input("开始日期", value=datetime(2027, 1, 1))
            end_date = c2.date_input("结束日期", value=datetime(2027, 1, 30))
            submitted = st.form_submit_button("创建并同步到云端")

            if submitted:
                clean_code = invite_code.strip().upper()
                if not clean_code:
                    st.warning("请设置邀请码。")
                elif end_date < start_date:
                    st.error("结束日期不能早于开始日期！")
                elif load_data(clean_code) is not None:
                    st.error(f"邀请码 `{clean_code}` 已被占用，请换一个。")
                else:
                    new_data = {
                        "project_name": project_name.strip() or "未命名项目",
                        "invite_code": clean_code,
                        "start_date": start_date.strftime("%Y-%m-%d"),
                        "end_date": end_date.strftime("%Y-%m-%d"),
                        "stage_ratios": {
                            "planning": 1 / 3,
                            "production": 1 / 6,
                            "testing": 1 / 2,
                        },
                        "members": [],
                        "tasks": [],
                    }
                    save_data(new_data)
                    st.session_state["active_invite_code"] = clean_code
                    st.session_state["show_schedule"] = False
                    st.success("项目创建成功并已保存到云端！")
                    st.rerun()
    st.stop()

# --- 项目已存在：展示侧边栏 ---
st.sidebar.header(f"📌 {data['project_name']}")
st.sidebar.write(f"**邀请码：** `{data['invite_code']}`")
st.sidebar.write(f"**周期：** {data['start_date']} 至 {data['end_date']}")

if st.sidebar.button("🚪 切换 / 退出当前项目"):
    st.session_state["active_invite_code"] = ""
    st.session_state["show_schedule"] = False
    st.rerun()

# 重新创建项目（清空当前项目数据）
st.sidebar.divider()
with st.sidebar.expander("🔄 重新创建项目（危险区）"):
    st.warning("点击后将清空当前所有队员和任务，回到创建项目页面。")
    if st.button("确认清空并重新创建"):
        supabase = get_supabase_client()
        supabase.table("projects").delete().eq("invite_code", data["invite_code"]).execute()
        st.session_state["active_invite_code"] = ""
        st.session_state["show_schedule"] = False
        st.rerun() 

# === 步骤导航状态初始化 ===
if "current_step" not in st.session_state:
    st.session_state["current_step"] = 1
def go_to_step(step):
    st.session_state["current_step"] = step
step_labels = {
    1: "1. 队员与不可用日",
    2: "2. 任务录入与分工",
    3: "3. 阶段时间与预警",
}

# 顶部步骤切换条（点击也能直接跳转，和底部按钮同步）
st.radio(
    "当前流程",
    options=[1, 2, 3],
    format_func=lambda s: step_labels[s],
    horizontal=True,
    label_visibility="collapsed",
    key="current_step",
)
st.divider()

# --- 生成项目期间所有日期供勾选 ---
start_dt = datetime.strptime(data["start_date"], "%Y-%m-%d")
end_dt = datetime.strptime(data["end_date"], "%Y-%m-%d")
all_date_options = [
    (start_dt + timedelta(days=i)).strftime("%Y-%m-%d")
    for i in range((end_dt - start_dt).days + 1)
]

# === 第 1 页: 队员与不可用日 ===
if st.session_state["current_step"] == 1:
    st.subheader("添加队员并勾选不可用日（考试周 / 补习日）")
    with st.form("add_member_form"):
        m_name = st.text_input("队员姓名")
        m_unavail = st.multiselect("选择不可用日期", options=all_date_options)
        if st.form_submit_button("添加 / 更新队员"):
            clean_name = m_name.strip()
            if not clean_name:
                st.warning("请输入队员姓名。")
            else:
                updated = False
                for m in data["members"]:
                    if m["name"] == clean_name:
                        m["unavailable_dates"] = sorted(m_unavail)
                        updated = True
                        break
                if not updated:
                    data["members"].append(
                        {"name": clean_name, "unavailable_dates": sorted(m_unavail)}
                    )
                save_data(data)
                st.success(f"已保存队员：{clean_name}")
                st.rerun()

    if data["members"]:
        st.write("**当前团队成员：**")
        for idx, m in enumerate(data["members"]):
            col_info, col_del = st.columns([5, 1])
            unavail_str = (
                "、".join(m["unavailable_dates"]) if m["unavailable_dates"] else "全勤"
            )
            col_info.write(f"- **{m['name']}**（不可用日：{unavail_str}）")
            if col_del.button("删除", key=f"del_member_{idx}"):
                removed_name = m["name"]
                data["members"].pop(idx)
                data["tasks"] = [
                    t for t in data["tasks"] if t["owner"] != removed_name
                ]
                save_data(data)
                st.rerun()
    else:
        st.info("还没有队员，请先在上方添加。")

# 底部「下一步」按钮
    st.divider()
    _, col_next = st.columns([5, 1])
    col_next.button(
        "下一步 ➡️",
        type="primary",
        use_container_width=True,
        on_click=go_to_step,
        args=(2,),
    )

# === 第 2 页: 任务录入与分工 ===
elif st.session_state["current_step"] == 2:
    st.subheader("录入任务并指派负责人")
    member_names = [m["name"] for m in data["members"]]
    stage_labels = {
        "planning": "规划设计 (Planning)",
        "production": "核心制作 (Production)",
        "testing": "测试彩排 (Testing)",
    }

    if not member_names:
        st.warning("请先在「队员与不可用日」页面添加至少 1 名队员。")
    else:
        with st.form("add_task_form"):
            t_title = st.text_input("任务名称")
            col1, col2 = st.columns(2)
            t_owner = col1.selectbox("负责人", options=member_names)
            t_stage = col2.selectbox(
                "所属阶段",
                options=["planning", "production", "testing"],
                format_func=lambda k: stage_labels[k],
            )
            if st.form_submit_button("添加任务"):
                if not t_title.strip():
                    st.warning("请输入任务名称。")
                else:
                    data["tasks"].append(
                        {
                            "title": t_title.strip(),
                            "owner": t_owner,
                            "stage": t_stage,
                        }
                    )
                    save_data(data)
                    st.success(f"已添加任务：{t_title.strip()}")
                    st.rerun()

    if data["tasks"]:
        st.write("**当前任务清单：**")
        for idx, t in enumerate(data["tasks"]):
            col_info, col_del = st.columns([5, 1])
            col_info.write(
                f"{idx + 1}. **{t['title']}** — 负责人：`{t['owner']}` | 阶段：`{stage_labels[t['stage']]}`"
            )
            if col_del.button("删除", key=f"del_task_{idx}"):
                data["tasks"].pop(idx)
                save_data(data)
                st.rerun()

    # 底部「上一步 / 下一步」按钮
# 底部「上一步 / 下一步」按钮
    st.divider()
    col_prev, _, col_next = st.columns([1, 4, 1])
    col_prev.button(
        "⬅️ 上一步",
        use_container_width=True,
        on_click=go_to_step,
        args=(1,),
    )
    col_next.button(
        "下一步 ➡️",
        type="primary",
        use_container_width=True,
        on_click=go_to_step,
        args=(3,),
    )

# === 第 3 页: 阶段时间与预警 ===
elif st.session_state["current_step"] == 3:
    st.subheader("系统计算结果与预警")

    if "show_schedule" not in st.session_state:
        st.session_state["show_schedule"] = False

    if st.button("🚀 生成最新时间表与预警报告", type="primary"):
        st.session_state["show_schedule"] = True

    if not st.session_state["show_schedule"]:
        st.info("录入完队员与任务后，点击上方按钮即可生成三阶段时间表与风险预警。")
    else:
        eff = calculate_effective_days(
            data["start_date"], data["end_date"], data["members"]
        )
        if "error" in eff:
            st.error(eff["error"])
        else:
            c1, c2, c3 = st.columns(3)
            c1.metric("总日历天数", f"{eff['total_calendar_days']} 天")
            c2.metric("全队有效天数", f"{eff['team_effective_days']} 天")
            c3.metric("全队停摆日", f"{len(eff['team_blackout_dates'])} 天")

            if eff["team_blackout_dates"]:
                st.warning(
                    f"以下日期全员均不可用，系统已自动跳过：{', '.join(eff['team_blackout_dates'])}"
                )

            # 单人过载检测
            st.divider()
            st.write("### 🩺 单人过载检测")
            overload_warnings = detect_member_overload(
                data["members"], data["tasks"], eff["member_effective_days"]
            )
            if overload_warnings:
                for w in overload_warnings:
                    st.error(w)
            else:
                st.success("✅ 当前人员分工与有效天数匹配良好，未检测到明显单人过载。")

            # 阶段切分结果
            stages = split_stages(
                data["start_date"],
                data["end_date"],
                eff["team_blackout_dates"],
                data["stage_ratios"],
            )
            st.divider()
            st.write("### 📅 三阶段时间表（已扣除全队停摆日）")
            if "error" in stages:
                st.error(stages["error"])
            else:
                sc1, sc2, sc3 = st.columns(3)
                sc1.info(
                    f"**1. 规划设计**\n\n"
                    f"{stages['planning']['start_date']} ~ {stages['planning']['end_date']}\n\n"
                    f"共 **{stages['planning']['effective_days']}** 个有效天"
                )
                sc2.warning(
                    f"**2. 核心制作**\n\n"
                    f"{stages['production']['start_date']} ~ {stages['production']['end_date']}\n\n"
                    f"共 **{stages['production']['effective_days']}** 个有效天"
                )
                sc3.success(
                    f"**3. 测试彩排（防翻车护栏）**\n\n"
                    f"{stages['testing']['start_date']} ~ {stages['testing']['end_date']}\n\n"
                    f"共 **{stages['testing']['effective_days']}** 个有效天"
                )
                # 可视化三阶段占比条
                total_eff = (
                    stages["planning"]["effective_days"]
                    + stages["production"]["effective_days"]
                    + stages["testing"]["effective_days"]
                )
                p_pct = stages["planning"]["effective_days"] / total_eff * 100
                pr_pct = stages["production"]["effective_days"] / total_eff * 100
                t_pct = stages["testing"]["effective_days"] / total_eff * 100

                st.markdown(
                    f"""
                    <div style="display:flex; height:28px; border-radius:8px; overflow:hidden; margin-top:12px; font-size:13px; color:white; text-align:center; line-height:28px; font-weight:bold;">
                        <div style="width:{p_pct:.1f}%; background-color:#3b82f6;">规划 {p_pct:.0f}%</div>
                        <div style="width:{pr_pct:.1f}%; background-color:#f59e0b;">制作 {pr_pct:.0f}%</div>
                        <div style="width:{t_pct:.1f}%; background-color:#10b981;">测试彩排 {t_pct:.0f}%</div>
                    </div>
                    """,
                    unsafe_allow_html=True,
                )
          # 1. 先计算布鲁克斯法则沟通损耗
            st.divider()
            st.write("### 📉 布鲁克斯法则：加人沟通损耗推演")
            add_n = st.number_input(
                "假设临时再拉几个人进组？", min_value=1, max_value=10, value=1
            )
            b_cost = brooks_law_cost(len(data["members"]), add_n=add_n)
            st.write(
                f"当前 **{b_cost['current_members']}** 人，沟通通道数为 **{b_cost['current_channels']}** 条；"
                f"如果再加 **{add_n}** 人（共 {b_cost['new_members']} 人），沟通通道会变成 **{b_cost['new_channels']}** 条"
                f"（暴增 **+{b_cost['added_channels']}** 条协调成本）。"
            )

            # 2. 再放一键导出规划报告（此时 b_cost 和 add_n 都已经算好了）
            if "error" not in stages:
                st.divider()
                st.write("### 📥 导出规划报告")
                report_md = generate_markdown_report(
                    data, eff, stages, overload_warnings, b_cost, add_n
                )
                st.download_button(
                    label="下载 Markdown 规划报告 (.md)",
                    data=report_md,
                    file_name=f"{data['project_name']}_时间规划报告.md",
                    mime="text/markdown",
                )

    # 第 3 页底部也顺手放一个「上一步」方便回去改数据
    st.divider()
    col_prev, _ = st.columns([1, 5])
    col_prev.button(
        "⬅️ 返回修改任务",
        use_container_width=True,
        on_click=go_to_step,
        args=(2,),
    )
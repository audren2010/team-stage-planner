from datetime import datetime, timedelta


def calculate_effective_days(start_date_str, end_date_str, members):
    """
    计算项目的总日历天数、全队有效天数，以及每个队员的个人有效天数。
    
    参数:
        start_date_str (str): 开始日期，格式 "YYYY-MM-DD"
        end_date_str (str): 结束日期，格式 "YYYY-MM-DD"
        members (list): 队员列表，每个元素是包含 "name" 和 "unavailable_dates" 的字典
    """
    start_dt = datetime.strptime(start_date_str, "%Y-%m-%d")
    end_dt = datetime.strptime(end_date_str, "%Y-%m-%d")

    if end_dt < start_dt:
        return {"error": "结束日期不能早于开始日期"}

    # 1. 生成项目期间的所有日期列表
    total_days = (end_dt - start_dt).days + 1
    all_dates = set()
    for i in range(total_days):
        day_str = (start_dt + timedelta(days=i)).strftime("%Y-%m-%d")
        all_dates.add(day_str)

    # 2. 如果还没有队员，全队有效天数就是总天数
    if not members:
        return {
            "total_calendar_days": total_days,
            "team_blackout_dates": [],
            "team_effective_days": total_days,
            "member_effective_days": {}
        }

    # 3. 计算“全队停摆日”（所有队员在这一天都不可用）
    # 取每个队员不可用日期集合的交集，且只统计在项目起止时间内的日期
    blackout_sets = []
    member_effective_days = {}

    for m in members:
        name = m["name"]
        # 过滤掉不在项目起止时间内的不可用日
        valid_unavail = set(m["unavailable_dates"]).intersection(all_dates)
        blackout_sets.append(valid_unavail)
        member_effective_days[name] = total_days - len(valid_unavail)

    team_blackout_dates = sorted(list(set.intersection(*blackout_sets)))
    team_effective_days = total_days - len(team_blackout_dates)

    return {
        "total_calendar_days": total_days,
        "team_blackout_dates": team_blackout_dates,
        "team_effective_days": team_effective_days,
        "member_effective_days": member_effective_days
    }


def split_stages(start_date_str, end_date_str, team_blackout_dates, stage_ratios=None):
    """
    根据全队有效天数，按比例切分出三个阶段的起止日期。
    
    参数:
        start_date_str (str): 开始日期 "YYYY-MM-DD"
        end_date_str (str): 结束日期 "YYYY-MM-DD"
        team_blackout_dates (list): 全队停摆日列表
        stage_ratios (dict): 比例字典，默认 1/3 : 1/6 : 1/2
    """
    if stage_ratios is None:
        stage_ratios = {"planning": 1/3, "production": 1/6, "testing": 1/2}

    start_dt = datetime.strptime(start_date_str, "%Y-%m-%d")
    end_dt = datetime.strptime(end_date_str, "%Y-%m-%d")
    blackout_set = set(team_blackout_dates)

    # 1. 提取所有全队有效工作日（按时间顺序排列）
    total_days = (end_dt - start_dt).days + 1
    effective_dates = []
    for i in range(total_days):
        day_str = (start_dt + timedelta(days=i)).strftime("%Y-%m-%d")
        if day_str not in blackout_set:
            effective_dates.append(day_str)

    n = len(effective_dates)
    if n < 3:
        return {"error": f"有效天数仅剩 {n} 天，不足以切分三个阶段，请调整项目周期或不可用日"}

    # 2. 按比例分配有效天数（至少各给 1 天，多余的余数归给 testing）
    plan_days = max(1, round(n * stage_ratios["planning"]))
    prod_days = max(1, round(n * stage_ratios["production"]))

    # 防止前两个阶段把天数占光，导致测试阶段为 0
    if plan_days + prod_days >= n:
        prod_days = max(1, n - plan_days - 1)
    test_days = n - plan_days - prod_days

    # 3. 切出每个阶段对应的日期列表
    plan_list = effective_dates[:plan_days]
    prod_list = effective_dates[plan_days : plan_days + prod_days]
    test_list = effective_dates[plan_days + prod_days :]

    return {
        "planning": {
            "effective_days": len(plan_list),
            "start_date": plan_list[0],
            "end_date": plan_list[-1]
        },
        "production": {
            "effective_days": len(prod_list),
            "start_date": prod_list[0],
            "end_date": prod_list[-1]
        },
        "testing": {
            "effective_days": len(test_list),
            "start_date": test_list[0],
            "end_date": test_list[-1]
        }
    }


def brooks_law_cost(current_n, add_n=1):
    """
    根据布鲁克斯法则 E = n(n-1)/2，计算当前沟通通道数，以及再加人后的损耗增长。
    """
    if current_n < 0 or add_n < 0:
        return {"error": "人数不能为负数"}

    current_channels = current_n * (current_n - 1) // 2
    new_n = current_n + add_n
    new_channels = new_n * (new_n - 1) // 2
    added_channels = new_channels - current_channels

    return {
        "current_members": current_n,
        "current_channels": current_channels,
        "new_members": new_n,
        "new_channels": new_channels,
        "added_channels": added_channels
    }

def detect_member_overload(members, tasks, member_effective_days):
    """
    检测单人过载情况：
    1. 某人被指派了任务，但个人有效天数为 0（极度危险）。
    2. 某人有效天数低于团队平均有效天数的 60%，却依然承担了任务。
    3. 某人承担的任务数量 >= 团队总任务数的一半（且总任务数 >= 3），或人均任务量的 1.5 倍以上。
    """
    warnings = []
    if not members or not tasks:
        return warnings

    # 统计每个人承担的任务数
    task_counts = {m["name"]: 0 for m in members}
    for t in tasks:
        owner = t["owner"]
        if owner in task_counts:
            task_counts[owner] += 1

    avg_days = sum(member_effective_days.values()) / len(members) if members else 0
    avg_tasks = len(tasks) / len(members) if members else 0

    for m in members:
        name = m["name"]
        days = member_effective_days.get(name, 0)
        count = task_counts.get(name, 0)

        if count > 0 and days == 0:
            warnings.append(f"🚨 **{name}** 被分配了 {count} 个任务，但个人有效天数为 **0 天**（极度过载，请立即转交任务）！")
        elif count > 0 and days < avg_days * 0.6:
            warnings.append(f"⚠️ **{name}** 的有效天数仅剩 **{days} 天**（远低于团队平均 {avg_days:.1f} 天），却承担了 {count} 个任务，建议减负。")
        elif len(tasks) >= 3 and count >= max(2, avg_tasks * 1.5):
            warnings.append(f"⚠️ **{name}** 承担了 **{count} 个任务**（团队人均 {avg_tasks:.1f} 个），任务过于集中，建议拆分或均摊。")

    return warnings

def generate_markdown_report(data, eff, stages, overload_warnings, b_cost, add_n):
    """
    生成可直接下载或复制到团队群的 Markdown 格式规划报告。
    """
    lines = [
        f"# {data['project_name']} — 团队时间与阶段规划报告",
        "",
        f"- **项目邀请码**：`{data['invite_code']}`",
        f"- **项目周期**：{data['start_date']} 至 {data['end_date']}（共 {eff['total_calendar_days']} 天）",
        f"- **全队有效天数**：{eff['team_effective_days']} 天",
        f"- **全队停摆日**：{', '.join(eff['team_blackout_dates']) if eff['team_blackout_dates'] else '无'}",
        "",
        "## 一、三阶段时间表（人月神话法则）",
        f"- **规划设计 (Planning)**：{stages['planning']['start_date']} ~ {stages['planning']['end_date']}（{stages['planning']['effective_days']} 个有效天）",
        f"- **核心制作 (Production)**：{stages['production']['start_date']} ~ {stages['production']['end_date']}（{stages['production']['effective_days']} 个有效天）",
        f"- **测试彩排 (Testing)**：{stages['testing']['start_date']} ~ {stages['testing']['end_date']}（{stages['testing']['effective_days']} 个有效天）",
        "",
        "## 二、单人过载检测",
    ]

    if overload_warnings:
        for w in overload_warnings:
            # 去掉表情符号和粗体标记，保持纯文本清晰
            lines.append(f"- {w}")
    else:
        lines.append("- 当前人员分工与有效天数匹配良好，未检测到明显单人过载。")

    lines.extend([
        "",
        "## 三、任务分工清单",
    ])
    stage_names = {
        "planning": "规划设计",
        "production": "核心制作",
        "testing": "测试彩排",
    }
    if data["tasks"]:
        for idx, t in enumerate(data["tasks"], start=1):
            lines.append(f"{idx}. **{t['title']}** — 负责人：{t['owner']} | 阶段：{stage_names[t['stage']]}")
    else:
        lines.append("- 暂无任务")

    lines.extend([
        "",
        "## 四、布鲁克斯法则沟通损耗",
        f"- 当前团队：{b_cost['current_members']} 人（{b_cost['current_channels']} 条沟通通道）",
        f"- 若再加 {add_n} 人：{b_cost['new_members']} 人（{b_cost['new_channels']} 条沟通通道，新增 +{b_cost['added_channels']} 条协调成本）",
    ])

    return "\n".join(lines)


# --- 本地快速测试 ---
if __name__ == "__main__":
    test_members = [
        {"name": "小明", "unavailable_dates": ["2027-01-05", "2027-01-06", "2027-01-12"]},
        {"name": "小红", "unavailable_dates": ["2027-01-05", "2027-01-18"]}
    ]
    eff_result = calculate_effective_days("2027-01-01", "2027-01-10", test_members)
    print("1. 有效天数:", eff_result)

    stages_result = split_stages(
        "2027-01-01", "2027-01-10", eff_result["team_blackout_dates"]
    )
    print("2. 阶段切分:", stages_result)

    brooks_result = brooks_law_cost(len(test_members), add_n=2)
    print("3. 加人沟通损耗:", brooks_result)
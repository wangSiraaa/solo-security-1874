"""基准块换装：老量具纸单跨台兑现的端到端演示（全部虚构设备，无第三方依赖）。

运行： python3 demo_relocation.py
每节对应题面的一条验收要求，最后直接回答：
    “换用新基准块以后，老量具的纸单最迟哪一拍能交到工位？”
"""

from __future__ import annotations

from probestation.relocation_scenarios import (
    ARRIVAL,
    FINAL_BEAT,
    NEW_MEASURE_FROM,
    acceptance_run,
    audit_trail_run,
    block_corrected_offset_four,
    block_genuine_remeasure_eight,
    cross_batch_borrow_blocked,
    double_spend_blocked,
    lookalike_run,
    outside_grade_pending_cert,
    same_grade_replacement_run,
    sync_open_demo,
    unsigned_pairing_when_not_both_open,
    window_before_arrival_held,
    wrong_work_order_blocked,
)


def hr(title: str) -> None:
    print()
    print("=" * 76)
    print(title)
    print("=" * 76)


def show_decision(tag: str, d) -> None:
    print(f"  {tag}: 状态={d.status:<9} 校值={d.new_value} "
          f"台位={d.receiving_station} 班次={d.receiving_shift}")
    for r in d.reasons:
        print(f"        · {r}")


def main() -> None:
    hr("0. 拍序：旧台第4拍停用；新台第3拍起在用、测量第5拍才开放（晚一拍）")
    print(f"  同步开门窗 = 第3、4拍（两台同时在用，才可签基准换算）")
    print(f"  货车到场 = 第{ARRIVAL}拍；新台班次 S-NEW 在岗 5..8、准许带 [5, 7]")
    print(f"  委托 WO-77：领料窗 [6, 7]，交接末拍 = 第{FINAL_BEAT}拍")

    hr("1. 同步开门配对：教学件甲旧值 4，同档平移 +2，新台校值 = 6")
    demo = sync_open_demo()
    print(f"  第3拍两台同时在用 = {demo['both_open_at_beat_3']}；"
          f"配对明示 both_stations_in_use = {demo['pairing'].both_stations_in_use}")
    print(f"  保留旧台认槽 {demo['origin_slot_kept']}；换算 {4} + 2 = {demo['converted']:g}")

    hr("2. 验收主单：两法各演示一次，求最迟可交拍")
    run = acceptance_run()
    t = run["transfer_latest"]
    print(f"  法一 转台联(对照联)：可交拍 {t.deliverable_beats}，"
          f"最早第{t.earliest}拍，最迟第{t.latest}拍")
    show_decision("第7拍实交", run["transfer_at_latest"])
    r = run["remeasure_latest"]
    print(f"  法二 旧纸+新台补测：可交拍 {r.deliverable_beats}，"
          f"最早第{r.earliest}拍，最迟第{r.latest}拍；"
          f"补测发生在第{run['remeasure_record'].beat}拍（新台开放首拍）")
    show_decision("第7拍实交", run["remeasure_at_latest"])
    print()
    print(f"  ★ 回答：老量具纸单最迟第 {t.latest} 拍（= 委托交接末拍）交到新工位；")
    print(f"    对照联可货到直提；须等重测的，按委托末拍判断过期与否——两法同限。")

    hr("3. 拦截一：实物配对被更正为 +4（4 -> 8，越出本班 [5, 7]）")
    b1 = block_corrected_offset_four()
    print(f"  更正后换算值 = {b1['value']:g}")
    show_decision("交货判定", b1["decision"])

    hr("4. 拦截二：补一次真正的校准读到 8")
    b2 = block_genuine_remeasure_eight()
    show_decision("交货判定", b2["decision"])

    hr("5. 留件：值仍为 6，但领料窗 [4, 5] 早于货车第 6 拍到达")
    w = window_before_arrival_held()
    print(f"  扫描结论 = {w['result'].blocking_status}（{w['result'].reason}）")
    show_decision("第6拍判定", w["decision"])

    hr("6. 两个相似件：新旧料册只认甲 —— 甲照发，另一件被拦，不串单")
    lk = lookalike_run()
    show_decision("甲 JIA", lk["real"])
    show_decision("相似件 JIA-LIKE", lk["fake"])
    print(f"  模拟仓实交记录：{lk['issue_record'].part_id} -> "
          f"{lk['issue_record'].client_class} / {lk['issue_record'].shift_id}")

    hr("7. 重开同号工单：原始签收查得到，同一实物不得发两间课室")
    ds = double_spend_blocked()
    show_decision("首次签发", ds["first"])
    show_decision("同号工单再发", ds["second"])

    hr("8. 落错工作单：旧联停用授权，补回正确工单也不能复活")
    wo = wrong_work_order_blocked()
    show_decision("错单交付", wo["decision"])
    show_decision("补正后重试", wo["retry"])

    hr("9. 异批借号 / 非同步配对 / 档外件")
    show_decision("异批件持甲联", cross_batch_borrow_blocked()["decision"])
    show_decision("旧台停用后配对", unsigned_pairing_when_not_both_open()["decision"])
    pend = outside_grade_pending_cert()
    print(f"  档外件签配对：{pend['raised'].code} —— {pend['raised'].reason}")

    hr("10. 同档换件：总换算表不修订，只多占一次新台开放测量时间")
    sg = same_grade_replacement_run()
    print(f"  表修订号 {sg['revision_before']} -> {sg['revision_after']}（不变）")
    print(f"  新台测量位占用：第5拍 {sg['beat5_slots']} 个，第6拍 {sg['beat6_slots']} 个")

    hr("11. 审计：一份存档真正经过的台号（保留原认槽/换算可复核）")
    au = audit_trail_run()
    print(f"  转台联 {au['slip'].slip_id} 的台号轨迹：{' -> '.join(au['trail'])}")

    print("\n完成。")


if __name__ == "__main__":
    main()

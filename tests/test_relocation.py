"""基准块换装流程的自检（stdlib only，随 python3 -m tests.run_tests 一起运行）。"""

from __future__ import annotations

from probestation.relocate import (
    BLOCKED,
    DELIVERED,
    EXPIRED,
    HELD,
    METHOD_REMEASURE,
    METHOD_TRANSFER,
    PENDING_CERT,
    RuleError,
)
from probestation.relocation_scenarios import (
    ARRIVAL,
    FINAL_BEAT,
    NEW_ID,
    OLD_ID,
    acceptance_run,
    audit_trail_run,
    block_corrected_offset_four,
    block_genuine_remeasure_eight,
    build_desk,
    consignment,
    cross_batch_borrow_blocked,
    double_spend_blocked,
    expired_remeasure_run,
    lookalike_run,
    outside_grade_pending_cert,
    part_jia,
    same_grade_replacement_run,
    sync_open_demo,
    unsigned_pairing_when_not_both_open,
    window_before_arrival_held,
    wrong_work_order_blocked,
)


# --------------------------------------------------------------------------
# 验收主单：两法均可交，且都交在新台已签班次；最迟拍 = 交接末拍
# --------------------------------------------------------------------------
def test_acceptance_transfer_latest_is_final_beat():
    run = acceptance_run()
    res = run["transfer_latest"]
    assert res.earliest == ARRIVAL          # 货一到就能提
    assert res.latest == FINAL_BEAT         # 最迟第 7 拍（交接末拍）
    assert res.deliverable_beats == (6, 7)
    d = run["transfer_at_latest"]
    assert d.status == DELIVERED
    assert d.new_value == 6.0
    assert d.receiving_station == NEW_ID
    assert d.receiving_shift == "S-NEW"
    assert d.pickup_slip.vehicle_id == "V-9"


def test_acceptance_remeasure_latest_is_final_beat():
    run = acceptance_run()
    res = run["remeasure_latest"]
    assert res.earliest == ARRIVAL
    assert res.latest == FINAL_BEAT
    d = run["remeasure_at_latest"]
    assert d.status == DELIVERED
    assert d.new_value == 6.0
    assert d.receiving_station == NEW_ID
    # 补测确实多占了一次新台开放测量时间（第 5 拍）
    assert run["desks"][1].measure_slots_used(5) == 1


def test_teaching_arithmetic_four_plus_two_is_six():
    demo = sync_open_demo()
    assert demo["both_open_at_beat_3"]
    assert demo["converted"] == 6.0
    assert demo["origin_slot_kept"] == "槽甲"


# --------------------------------------------------------------------------
# 拦截：配对更正为 +4 / 真正校准读到 8 —— 均越 5..7 准许带
# --------------------------------------------------------------------------
def test_corrected_offset_four_blocked():
    run = block_corrected_offset_four()
    assert run["value"] == 8.0
    assert run["decision"].status == BLOCKED
    assert run["corrected"].superseded_by is None
    # 制联所凭的旧配对已在更正时被新件取代
    desk = run["desk"]
    pairing_used = desk.transfer_slips[run["slip"].slip_id].pairing_id
    assert desk.pairings[pairing_used].superseded_by is None


def test_genuine_remeasure_eight_blocked():
    run = block_genuine_remeasure_eight()
    assert run["decision"].status == BLOCKED
    assert "准许范围" in run["decision"].reasons[0]
    # 越带交货被拒后，该旧纸已被停用授权
    assert "OLD" in next(iter(run["desk"].old_slips))
    assert next(iter(run["desk"].old_slips)) in run["desk"].invalidated_slips


def test_blocked_slip_cannot_be_revived():
    run = wrong_work_order_blocked()
    assert run["decision"].status == BLOCKED
    assert run["retry"].status == BLOCKED
    assert "停用授权" in run["retry"].reasons[0]


# --------------------------------------------------------------------------
# 留件：值仍合规，但领料窗早于货车到达
# --------------------------------------------------------------------------
def test_window_before_arrival_holds_part():
    run = window_before_arrival_held()
    assert run["result"].blocking_status == HELD
    assert run["result"].deliverable_beats == ()
    assert run["decision"].status == HELD
    assert "领料窗" in run["decision"].reasons[0]


# --------------------------------------------------------------------------
# 相似件不串单：甲照发、册不认的一件被拦，实交记录只记甲
# --------------------------------------------------------------------------
def test_lookalike_parts_do_not_cross_orders():
    run = lookalike_run()
    assert run["real"].status == DELIVERED
    assert run["fake"].status == BLOCKED
    assert run["issue_record"].part_id == "JIA"
    assert set(run["desk"].warehouse.issues) == {"JIA"}


# --------------------------------------------------------------------------
# 重开同号工单：同一实物不得发两间课室
# --------------------------------------------------------------------------
def test_double_spend_same_part_blocked():
    run = double_spend_blocked()
    assert run["first"].status == DELIVERED
    assert run["second"].status == BLOCKED
    assert "禁止再发" in run["second"].reasons[0]


# --------------------------------------------------------------------------
# 过期：重测台开工（第5拍）晚于委托末拍（第4拍）
# --------------------------------------------------------------------------
def test_remeasure_after_final_beat_expires():
    run = expired_remeasure_run()
    assert run["result"].blocking_status == EXPIRED
    assert run["decision"].status == EXPIRED


# --------------------------------------------------------------------------
# 同档换件：总换算表不修订，只多占一次新台开放时间
# --------------------------------------------------------------------------
def test_same_grade_replacement_keeps_master_revision():
    run = same_grade_replacement_run()
    assert run["revision_before"] == run["revision_after"]
    assert run["beat5_slots"] == 1
    assert run["beat6_slots"] == 1


# --------------------------------------------------------------------------
# 借号：异批件不得持甲的转台联交货
# --------------------------------------------------------------------------
def test_cross_batch_borrow_blocked():
    run = cross_batch_borrow_blocked()
    assert run["decision"].status == BLOCKED
    assert "批次" in run["decision"].reasons[0]


# --------------------------------------------------------------------------
# 配对时两台未同时在用：记录留痕但未签，不能作换算依据
# --------------------------------------------------------------------------
def test_unsigned_pairing_unusable():
    run = unsigned_pairing_when_not_both_open()
    assert run["attempt"].both_stations_in_use is False
    assert run["attempt"].signed is False
    assert run["decision"].status == BLOCKED


# --------------------------------------------------------------------------
# 档外件只能等补证
# --------------------------------------------------------------------------
def test_outside_grade_pending_cert():
    run = outside_grade_pending_cert()
    assert isinstance(run["raised"], RuleError)
    assert run["raised"].code == PENDING_CERT


# --------------------------------------------------------------------------
# 审计台号：存档真正经过 旧台 -> 新台
# --------------------------------------------------------------------------
def test_audit_trail_shows_real_stations():
    run = audit_trail_run()
    assert run["trail"] == (OLD_ID, NEW_ID)


# --------------------------------------------------------------------------
# 配对签认的明示字段与区间约束
# --------------------------------------------------------------------------
def test_pairing_must_be_signed_while_both_open():
    desk = build_desk()
    jia = part_jia()
    # 第 2 拍新台尚未在用 -> 拒签
    try:
        desk.sign_pairing(jia, beat=2, offset=2.0)
        assert False, "应当拒签"
    except RuleError as exc:
        assert "两台未同时在用" in exc.reason
    # 第 3 拍同步开门 -> 可签，且记录明示同时在用
    pairing = desk.sign_pairing(jia, beat=3, offset=2.0)
    assert pairing.both_stations_in_use and pairing.signed


def test_verification_interval_enforced():
    desk = build_desk()
    jia = part_jia()
    pairing = desk.sign_pairing(jia, beat=3, offset=2.0, valid_from=3, valid_until=5)
    slip = desk.make_transfer_slip(jia, beat=4, work_order="WO-77", pairing=pairing)
    order = consignment()
    # 第 6 拍已超出校验区间 [3,5]
    d = desk.evaluate(jia, slip, order, ARRIVAL, beat=6, method=METHOD_TRANSFER)
    assert d.status == BLOCKED and "校验区间" in d.reasons[0]


# --------------------------------------------------------------------------
# 转台联法不占新台测量位；补测法占一个
# --------------------------------------------------------------------------
def test_transfer_uses_no_new_bench_slot():
    run = acceptance_run()
    desk_transfer, desk_remeasure = run["desks"]
    assert desk_transfer.measure_slots_used(6) == 0
    assert desk_remeasure.measure_slots_used(5) == 1

"""基准块换装的演练场景与“答案单”（全部虚构）。

统一拍序（教学件用）
--------------------
* 旧台 OLD 第 0..4 拍在用，第 4 拍停用；
* 新台 NEW 第 3 拍起在用，但 **测量** 第 5 拍才开放（晚一拍），每拍 1 个测量位；
* 第 3、4 拍两台同时在用——唯一可签配对换算的同步开门窗；
* 货车 V-9 第 6 拍到场；新台已签班次 SN 第 5..8 拍在岗、准许带 [5, 7]；
* 委托 WO-77 领料窗 [6, 7]、交接末拍第 7 拍。

教学件甲：旧台具名原值 4，同档平移 +2，新台校值应为 6（落在 5..7）。
"""

from __future__ import annotations

from dataclasses import replace
from typing import Dict, Tuple

from .relocate import (
    BLOCKED,
    DELIVERED,
    EXPIRED,
    HELD,
    METHOD_REMEASURE,
    METHOD_TRANSFER,
    PENDING_CERT,
    Consignment,
    MasterTable,
    Part,
    RelocationDesk,
    Shift,
    Station,
)

OLD_ID = "OLD-PROBE-BENCH"
NEW_ID = "NEW-PROBE-BENCH"

# 统一拍序
OLD_OPEN_FROM, OLD_OPEN_UNTIL = 0, 4
NEW_OPEN_FROM, NEW_OPEN_UNTIL = 3, 12
NEW_MEASURE_FROM = 5
ARRIVAL = 6
WINDOW = (6, 7)
FINAL_BEAT = 7

# 教学数字
JIA_OLD_VALUE = 4.0
PAIR_OFFSET = 2.0
EXPECTED_NEW_VALUE = 6.0
SHIFT_BAND = (5.0, 7.0)


def build_desk(new_measure_from: int = NEW_MEASURE_FROM, capacity: int = 1) -> RelocationDesk:
    old = Station(
        station_id=OLD_ID, benchmark="gauge-block-old",
        open_from=OLD_OPEN_FROM, open_until=OLD_OPEN_UNTIL,
    )
    new = Station(
        station_id=NEW_ID, benchmark="gauge-block-new",
        open_from=NEW_OPEN_FROM, open_until=NEW_OPEN_UNTIL,
        measure_from=new_measure_from, measure_capacity=capacity,
    )
    table = MasterTable(
        benchmark_old="gauge-block-old", benchmark_new="gauge-block-new",
        revision="master-2026-12-01",
        # 同档平移 +2 与配对签认一致；另一档 G7 用于“档外等补证”演示。
        grade_affine={"G2": (1.0, PAIR_OFFSET), "G1": (1.0, 0.0)},
    )
    shifts = (
        Shift("S-OLD", OLD_ID, 0, 4, (0.0, 100.0)),
        Shift("S-NEW", NEW_ID, 5, 8, SHIFT_BAND),
    )
    desk = RelocationDesk(old, new, table, shifts)
    desk.warehouse.admit(part_jia())
    return desk


def part_jia() -> Part:
    return Part(
        part_id="JIA", batch_id="B-2026-1", grade="G2",
        old_reading=JIA_OLD_VALUE, origin_slot="槽甲",
    )


def part_jia_lookalike() -> Part:
    """长得像甲的另一件：旧料册认、新料册不认（册只认甲）。"""
    return Part(
        part_id="JIA-LIKE", batch_id="B-2026-1", grade="G2",
        old_reading=4.0, origin_slot="槽甲",
        known_old_ledger=True, known_new_ledger=False,
    )


def part_other_batch() -> Part:
    """另一批次的同档件：即使读数一样也不许借甲的配对号。"""
    return Part(
        part_id="YI", batch_id="B-2026-2", grade="G2",
        old_reading=4.0, origin_slot="槽乙",
    )


def part_outside_grade() -> Part:
    """不在已签档内的件，只能等补证。"""
    return Part(
        part_id="BING", batch_id="B-2026-1", grade="G9",
        old_reading=4.0, origin_slot="槽丙",
    )


def consignment(
    window: Tuple[int, int] = WINDOW,
    final_beat: int = FINAL_BEAT,
    work_order: str = "WO-77",
    allowed: Tuple[str, ...] = (OLD_ID, NEW_ID),
) -> Consignment:
    return Consignment(
        consignment_id="C-001", work_order=work_order,
        client_class="修配课-新工位", allowed_stations=allowed,
        vehicle_id="V-9", window_from=window[0], window_until=window[1],
        final_beat=final_beat,
    )


# --------------------------------------------------------------------------
# 验收主单：旧台停用、新台晚一拍开放测量、到货后新台有班可交
# --------------------------------------------------------------------------
def acceptance_run() -> Dict[str, object]:
    """两种合法办件法各走一遍，并回答“最迟哪一拍”。"""
    desk = build_desk()
    jia = part_jia()
    order = consignment()

    # 第 3 拍两台同时在用：每轮先在旧台入口恢复具名原值，再做配对测试。
    pairing = desk.sign_pairing(jia, beat=3, offset=PAIR_OFFSET)
    assert pairing.both_stations_in_use

    # 法一：旧台第 4 拍按留档读数开转台联（对照联），带配对原件号。
    slip = desk.make_transfer_slip(jia, beat=4, work_order="WO-77", pairing=pairing)
    transfer_latest = desk.earliest_and_latest(
        jia, slip, order, arrival_beat=ARRIVAL, method=METHOD_TRANSFER
    )
    transfer_at_latest = desk.request_delivery(
        jia, slip, order, ARRIVAL, transfer_latest.latest, METHOD_TRANSFER
    )

    # 法二（另一合法方案）：旧纸在旧台兑现，新台第 5 拍开工即补测，检定员测到 6。
    desk2 = build_desk()
    pairing2 = desk2.sign_pairing(jia, beat=3, offset=PAIR_OFFSET)
    old_paper = desk2.admit_old_paper(jia, "WO-77")
    desk2.make_transfer_slip(jia, beat=4, work_order="WO-77", pairing=pairing2)  # 留档对照
    rm = desk2.remeasure(jia, beat=NEW_MEASURE_FROM, value=EXPECTED_NEW_VALUE)
    remeasure_latest = desk2.earliest_and_latest(
        jia, old_paper, order, ARRIVAL, METHOD_REMEASURE, remeasure_record=rm
    )
    remeasure_at_latest = desk2.request_delivery(
        jia, old_paper, order, ARRIVAL, remeasure_latest.latest,
        METHOD_REMEASURE, remeasure_record=rm,
    )

    return {
        "pairing": pairing,
        "transfer_slip": slip,
        "transfer_latest": transfer_latest,
        "transfer_at_latest": transfer_at_latest,
        "remeasure_record": rm,
        "remeasure_latest": remeasure_latest,
        "remeasure_at_latest": remeasure_at_latest,
        "desks": (desk, desk2),
    }


# --------------------------------------------------------------------------
# 拦截一：实物配对被更正为 +4（4 -> 8，越出 5..7）
# --------------------------------------------------------------------------
def block_corrected_offset_four() -> Dict[str, object]:
    desk = build_desk()
    jia = part_jia()
    order = consignment()
    pairing = desk.sign_pairing(jia, beat=3, offset=PAIR_OFFSET)
    corrected = desk.correct_pairing(pairing.pairing_id, beat=4, new_offset=4.0)
    slip = desk.make_transfer_slip(jia, beat=4, work_order="WO-77", pairing=corrected)
    decision = desk.evaluate(jia, slip, order, ARRIVAL, beat=6, method=METHOD_TRANSFER)
    return {"desk": desk, "corrected": corrected, "slip": slip, "decision": decision,
            "value": corrected.convert(JIA_OLD_VALUE)}


# --------------------------------------------------------------------------
# 拦截二：补一次真正的校准读到 8（越带）
# --------------------------------------------------------------------------
def block_genuine_remeasure_eight() -> Dict[str, object]:
    desk = build_desk()
    jia = part_jia()
    order = consignment()
    old_paper = desk.admit_old_paper(jia, "WO-77")
    rm = desk.remeasure(jia, beat=NEW_MEASURE_FROM, value=8.0)
    decision = desk.evaluate(
        jia, old_paper, order, ARRIVAL, beat=6,
        method=METHOD_REMEASURE, remeasure_record=rm,
    )
    return {"desk": desk, "remeasure": rm, "decision": decision}


# --------------------------------------------------------------------------
# 留件：值仍为 6，但领料窗提前到搬运车到达以前
# --------------------------------------------------------------------------
def window_before_arrival_held() -> Dict[str, object]:
    desk = build_desk()
    jia = part_jia()
    order = consignment(window=(4, 5), final_beat=FINAL_BEAT)
    pairing = desk.sign_pairing(jia, beat=3, offset=PAIR_OFFSET)
    slip = desk.make_transfer_slip(jia, beat=4, work_order="WO-77", pairing=pairing)
    result = desk.earliest_and_latest(
        jia, slip, order, arrival_beat=ARRIVAL, method=METHOD_TRANSFER
    )
    decision = desk.evaluate(jia, slip, order, ARRIVAL, beat=6, method=METHOD_TRANSFER)
    return {"desk": desk, "slip": slip, "result": result, "decision": decision}


# --------------------------------------------------------------------------
# 两个相似件：新旧料册只认甲，甲正常发出、相似件被拦，互不串单
# --------------------------------------------------------------------------
def lookalike_run() -> Dict[str, object]:
    desk = build_desk()
    jia = part_jia()
    like = part_jia_lookalike()
    desk.warehouse.admit(like)
    order = consignment()
    pairing = desk.sign_pairing(jia, beat=3, offset=PAIR_OFFSET)
    slip = desk.make_transfer_slip(jia, beat=4, work_order="WO-77", pairing=pairing)
    real = desk.request_delivery(jia, slip, order, ARRIVAL, beat=6, method=METHOD_TRANSFER)

    # 拿同一张联去发“长得像”的另一件：料册不认，拦截；甲的实交结果不受影响。
    fake = desk.request_delivery(like, slip, order, ARRIVAL, beat=6, method=METHOD_TRANSFER)
    return {"desk": desk, "real": real, "fake": fake,
            "issue_record": desk.warehouse.issues["JIA"]}


# --------------------------------------------------------------------------
# 过期：交接末拍提前到第 4 拍；重测台第 5 拍才开工
# --------------------------------------------------------------------------
def expired_remeasure_run() -> Dict[str, object]:
    desk = build_desk()
    jia = part_jia()
    order = consignment(final_beat=4)
    old_paper = desk.admit_old_paper(jia, "WO-77")
    # 第 5 拍才能补测：按委托末拍判断，已过期。
    rm = desk.remeasure(jia, beat=NEW_MEASURE_FROM, value=EXPECTED_NEW_VALUE)
    result = desk.earliest_and_latest(
        jia, old_paper, order, ARRIVAL, METHOD_REMEASURE, remeasure_record=rm
    )
    decision = desk.evaluate(
        jia, old_paper, order, ARRIVAL, beat=5,
        method=METHOD_REMEASURE, remeasure_record=rm,
    )
    return {"desk": desk, "result": result, "decision": decision}


# --------------------------------------------------------------------------
# 重开同号工单：原始签收查得到，同一实物不得再发第二间课室
# --------------------------------------------------------------------------
def double_spend_blocked() -> Dict[str, object]:
    desk = build_desk()
    jia = part_jia()
    order = consignment()
    pairing = desk.sign_pairing(jia, beat=3, offset=PAIR_OFFSET)
    slip = desk.make_transfer_slip(jia, beat=4, work_order="WO-77", pairing=pairing)
    first = desk.request_delivery(jia, slip, order, ARRIVAL, beat=6, method=METHOD_TRANSFER)
    reopened = replace(order, client_class="另一间课室")  # 同号工单、另一课室
    second = desk.request_delivery(
        jia, slip, reopened, ARRIVAL, beat=7, method=METHOD_TRANSFER
    )
    return {"desk": desk, "first": first, "second": second}


# --------------------------------------------------------------------------
# 落错工作单：旧联停用授权
# --------------------------------------------------------------------------
def wrong_work_order_blocked() -> Dict[str, object]:
    desk = build_desk()
    jia = part_jia()
    order = consignment(work_order="WO-99")  # 纸单开在 WO-77
    pairing = desk.sign_pairing(jia, beat=3, offset=PAIR_OFFSET)
    slip = desk.make_transfer_slip(jia, beat=4, work_order="WO-77", pairing=pairing)
    decision = desk.evaluate(jia, slip, order, ARRIVAL, beat=6, method=METHOD_TRANSFER)
    # 即便后来补回正确工单，该联也已停用，不得再授权交货。
    fixed_order = consignment(work_order="WO-77")
    retry = desk.evaluate(jia, slip, fixed_order, ARRIVAL, beat=6, method=METHOD_TRANSFER)
    return {"desk": desk, "decision": decision, "retry": retry}


# --------------------------------------------------------------------------
# 同档换件：不更新总换算表修订号，但多占一次新台开放测量时间
# --------------------------------------------------------------------------
def same_grade_replacement_run() -> Dict[str, object]:
    desk = build_desk(capacity=1)
    jia = part_jia()
    revision_before = desk.master.revision
    desk.remeasure(jia, beat=NEW_MEASURE_FROM, value=EXPECTED_NEW_VALUE)  # 占掉本拍唯一测量位
    desk.book_extra_slot_for_replacement(NEW_MEASURE_FROM + 1)            # 换件改到下一拍
    revision_after = desk.master.revision
    return {
        "desk": desk,
        "revision_before": revision_before,
        "revision_after": revision_after,
        "beat5_slots": desk.measure_slots_used(NEW_MEASURE_FROM),
        "beat6_slots": desk.measure_slots_used(NEW_MEASURE_FROM + 1),
    }


# --------------------------------------------------------------------------
# 借号：另一批次即使长得像也不许借甲的配对号
# --------------------------------------------------------------------------
def cross_batch_borrow_blocked() -> Dict[str, object]:
    desk = build_desk()
    jia = part_jia()
    yi = part_other_batch()
    order = consignment()
    pairing = desk.sign_pairing(jia, beat=3, offset=PAIR_OFFSET)
    slip = desk.make_transfer_slip(jia, beat=4, work_order="WO-77", pairing=pairing)
    decision = desk.evaluate(yi, slip, order, ARRIVAL, beat=6, method=METHOD_TRANSFER)
    return {"desk": desk, "decision": decision}


# --------------------------------------------------------------------------
# 非两台同在用时的配对：留痕但未签，不能作换算依据
# --------------------------------------------------------------------------
def unsigned_pairing_when_not_both_open() -> Dict[str, object]:
    desk = build_desk()
    jia = part_jia()
    attempt = desk.record_unsigned_attempt(jia, beat=6, offset=PAIR_OFFSET)  # 旧台已停用
    slip = _force_slip_from_pairing(desk, jia, attempt)
    decision = desk.evaluate(jia, slip, consignment(), ARRIVAL, beat=6, method=METHOD_TRANSFER)
    return {"desk": desk, "attempt": attempt, "decision": decision}


def _force_slip_from_pairing(desk: RelocationDesk, part: Part, pairing):
    """用未签配对强行制联（仅用于演示引擎拒收；正常路径走 make_transfer_slip）。"""
    from .relocate import TransferSlip

    slip = TransferSlip(
        slip_id=desk._next_id("TRF"), paired_part_id=part.part_id,
        pairing_id=pairing.pairing_id, batch_id=part.batch_id, grade=part.grade,
        work_order="WO-77", origin_slot=part.origin_slot,
        archived_reading=part.old_reading, issued_station=OLD_ID, issued_beat=4,
    )
    desk.transfer_slips[slip.slip_id] = slip
    return slip


# --------------------------------------------------------------------------
# 档外件：不在已签档内，只能等补证
# --------------------------------------------------------------------------
def outside_grade_pending_cert() -> Dict[str, object]:
    desk = build_desk()
    bing = part_outside_grade()
    try:
        desk.sign_pairing(bing, beat=3, offset=2.0)
        raised = None
    except Exception as exc:  # noqa: BLE001
        raised = exc
    return {"desk": desk, "raised": raised}


# --------------------------------------------------------------------------
# 审计：一份存档真正经过的台号（旧台制联 -> 新台交货）
# --------------------------------------------------------------------------
def audit_trail_run() -> Dict[str, object]:
    desk = build_desk()
    jia = part_jia()
    pairing = desk.sign_pairing(jia, beat=3, offset=PAIR_OFFSET)
    slip = desk.make_transfer_slip(jia, beat=4, work_order="WO-77", pairing=pairing)
    desk.request_delivery(jia, slip, consignment(), ARRIVAL, beat=6, method=METHOD_TRANSFER)
    return {"desk": desk, "slip": slip, "trail": desk.audit_path(slip.slip_id)}


# --------------------------------------------------------------------------
# 两台同步开门演示：第 3 拍同场配对，保留旧台认槽，换算有据
# --------------------------------------------------------------------------
def sync_open_demo() -> Dict[str, object]:
    desk = build_desk()
    jia = part_jia()
    both_open = desk.old.is_open(3) and desk.new.is_open(3)
    pairing = desk.sign_pairing(jia, beat=3, offset=PAIR_OFFSET)
    return {
        "desk": desk,
        "both_open_at_beat_3": both_open,
        "pairing": pairing,
        "converted": pairing.convert(JIA_OLD_VALUE),
        "origin_slot_kept": jia.origin_slot,
    }

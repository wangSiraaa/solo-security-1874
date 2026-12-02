"""基准块换装：老量具纸单跨台兑现的拍级规则（虚构演练，不接触真实硬件）。

背景
----
修配课从旧探头台搬到装了新基准块的新台。旧台仍可靠“签到重建 + 安装回单”
认出具名量具，再把原始采样值换成工作尺度；新台设备换了自己的尺度，跨台
使用必须再补一次 **基准换算签认**（同一对象在两台的配对测试）。

本模块把题面规则落成可执行的拍级模型：

* :class:`Station`        台号、基准块、在用拍、测量开放拍、停用拍、每拍测量位
* :class:`Part`           具名待修件（原件号、批次、档、旧台认槽、新旧料册登记）
* :class:`Pairing`        旧新台对同一对象的配对签认：只认同批/同档/校验区间，
                          并明示配对时两台是否同时在用
* :class:`MasterTable`    分档总换算表；更换声称同档的零件 **不** 更新表
* :class:`Shift`          已签班次：在岗拍区间 + 本班准许的校值带
* :class:`Consignment`    客户委托：允许接货台位、车次、领料窗、交接末拍、工单
* :class:`MockWarehouse`  模拟仓：同一个实物待修件不得发给两间课室
* :class:`TransferSlip`   转台联（对照联）：必带配对原件号，到货后凭有效换算直提
* :class:`RelocationDesk` 办件引擎：签配对、开转台联、新台补测、交货判定、
                          求“最迟可交拍”、按存档回放真正经过的台号

两种合法办件法
--------------
1. ``transfer``（转台联/对照联）：在旧台按留档读数开联，货已运到即可在任一
   委托允许且开放的台位凭有效换算直接提货，不占用新台测量位。
2. ``remeasure``（旧纸旧台兑现 + 新台现场补测）：旧联仍然有效，但新台要用
   自己的尺度对这一件补一次现场测量；多占一次新台开放的测量时间。
两法都必须按 **已签班次** 兑现实件，并把部件实际交给哪个班记录在案。
"""

from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass, field
from typing import Dict, List, Optional, Sequence, Tuple

# --------------------------------------------------------------------------
# 状态与办件法
# --------------------------------------------------------------------------
DELIVERED = "DELIVERED"        # 发件成功
BLOCKED = "BLOCKED"            # 拦截：合规性硬失败（料册/借号/工单/校值带/重复发料）
HELD = "HELD"                  # 留件：合规但时点不满足（货未到、窗已关、台未开、无班）
EXPIRED = "EXPIRED"            # 过期：晚于委托交接末拍，或重测台开工已晚于末拍
PENDING_CERT = "PENDING_CERT"  # 等补证：零件不在配对档内

METHOD_TRANSFER = "transfer"    # 转台联（对照联）直接提货
METHOD_REMEASURE = "remeasure"  # 旧纸兑现 + 新台现场测量


class RuleError(Exception):
    """规则拒绝。``code`` 取上面的状态常量，便于调用方分支处理。"""

    def __init__(self, reason: str, code: str = BLOCKED):
        super().__init__(reason)
        self.reason = reason
        self.code = code


# --------------------------------------------------------------------------
# 台、班次、零件
# --------------------------------------------------------------------------
@dataclass(frozen=True)
class Station:
    """一个台位。

    ``open_from/open_until`` 是“在用”区间（可做配对签认）；新台的 **测量**
    服务可能更晚才开放（``measure_from``），题面所谓“新台晚一拍才开放测量”。
    旧台 ``open_until`` 即停用前最后一拍。
    """

    station_id: str
    benchmark: str
    open_from: int
    open_until: int
    measure_from: Optional[int] = None
    measure_capacity: int = 1  # 每拍开放的现场测量位

    def __post_init__(self) -> None:
        if self.measure_from is None:
            object.__setattr__(self, "measure_from", self.open_from)

    def is_open(self, beat: int) -> bool:
        return self.open_from <= beat <= self.open_until

    def measurement_open(self, beat: int) -> bool:
        return self.is_open(beat) and beat >= (self.measure_from or self.open_from)


@dataclass(frozen=True)
class Shift:
    """已签班次：在某台某拍区间在岗，且只准许校值落在 ``band`` 内的件。"""

    shift_id: str
    station_id: str
    duty_from: int
    duty_until: int
    band: Tuple[float, float]
    signed: bool = True

    def on_duty(self, beat: int) -> bool:
        return self.signed and self.duty_from <= beat <= self.duty_until

    def permits(self, value: float) -> bool:
        return self.band[0] <= value <= self.band[1]


@dataclass(frozen=True)
class Part:
    """具名待修件。``origin_slot`` 保留旧台原认槽，供审计复核归属。"""

    part_id: str
    batch_id: str
    grade: str
    old_reading: float                 # 旧台具名原值（原始采样换成工作尺度后的留档）
    origin_slot: str
    known_old_ledger: bool = True      # 旧料册是否登记
    known_new_ledger: bool = True      # 新料册是否登记

    def known_to_both_ledgers(self) -> bool:
        return self.known_old_ledger and self.known_new_ledger


# --------------------------------------------------------------------------
# 配对签认与总换算表
# --------------------------------------------------------------------------
@dataclass(frozen=True)
class Pairing:
    """同一对象在旧/新两台的直接换算签认：new = slope * old + offset。

    只有同批、同档、落在校验区间内、且配对时两台同时在用的签认才可用于
    跨台换算；``both_stations_in_use`` 是记录必须明示的字段。
    """

    pairing_id: str
    part_id: str
    batch_id: str
    grade: str
    old_station: str
    new_station: str
    beat: int
    offset: float
    slope: float
    valid_from: int
    valid_until: int
    both_stations_in_use: bool
    signed: bool
    superseded_by: Optional[str] = None

    def in_verification_interval(self, beat: int) -> bool:
        return self.valid_from <= beat <= self.valid_until

    def convert(self, old_value: float) -> float:
        return self.slope * old_value + self.offset


@dataclass(frozen=True)
class MasterTable:
    """分档总换算表（旧基准块 -> 新基准块）。

    表只在基准块层面修订；把零件换成“声称同档”的另一件不动本表版本号。
    """

    benchmark_old: str
    benchmark_new: str
    revision: str
    grade_affine: Dict[str, Tuple[float, float]]  # grade -> (slope, offset)

    def convert_grade(self, grade: str, value: float) -> float:
        if grade not in self.grade_affine:
            raise RuleError(f"档 {grade} 不在总换算表内，只能等补证", PENDING_CERT)
        slope, offset = self.grade_affine[grade]
        return slope * value + offset

    def has_grade(self, grade: str) -> bool:
        return grade in self.grade_affine


# --------------------------------------------------------------------------
# 委托、纸单、补测记录
# --------------------------------------------------------------------------
@dataclass(frozen=True)
class Consignment:
    """客户委托：领料人所持的接货授权。"""

    consignment_id: str
    work_order: str
    client_class: str                 # 收货课室
    allowed_stations: Tuple[str, ...]
    vehicle_id: str                   # 搬运车次
    window_from: int                  # 领料窗起拍（含）
    window_until: int                 # 领料窗止拍（含）
    final_beat: int                   # 交接末拍

    def station_allowed(self, station_id: str) -> bool:
        return station_id in self.allowed_stations

    def in_window(self, beat: int) -> bool:
        return self.window_from <= beat <= self.window_until


@dataclass(frozen=True)
class TransferSlip:
    """转台联（对照联）：在旧台依据留档读数制作，必带配对原件号。"""

    slip_id: str
    paired_part_id: str       # 配对原件号——异件/异批不得借号
    pairing_id: str
    batch_id: str
    grade: str
    work_order: str
    origin_slot: str
    archived_reading: float
    issued_station: str
    issued_beat: int


@dataclass(frozen=True)
class OldPaperSlip:
    """老量具的旧纸单。落错工单或校值越本班准许带即被停用授权。"""

    slip_id: str
    part_id: str
    batch_id: str
    grade: str
    work_order: str
    origin_slot: str
    issued_station: str


@dataclass(frozen=True)
class RemeasureRecord:
    """新台用自己的尺度对这一件补做的一次现场测量（占一个测量位）。"""

    record_id: str
    part_id: str
    station_id: str
    beat: int
    value: float


@dataclass(frozen=True)
class PickupSlip:
    """提物单：按车辆与到场货件开具，未逾期，记录实际收货班次。"""

    slip_id: str
    consignment_id: str
    work_order: str
    vehicle_id: str
    part_id: str
    beat: int
    receiving_station: str
    receiving_shift: str


# --------------------------------------------------------------------------
# 审计留痕与模拟仓
# --------------------------------------------------------------------------
@dataclass(frozen=True)
class AuditEvent:
    document_id: str
    beat: int
    station_id: str
    action: str
    detail: dict = field(default_factory=dict)


@dataclass(frozen=True)
class IssueRecord:
    part_id: str
    work_order: str
    client_class: str
    station_id: str
    shift_id: str
    beat: int


class MockWarehouse:
    """模拟仓：实物件唯一，已签收件不得凭重开的同号工单再发第二间课室。"""

    def __init__(self) -> None:
        self._stock: Dict[str, str] = {}
        self.issues: Dict[str, IssueRecord] = {}

    def admit(self, part: Part) -> None:
        self._stock[part.part_id] = "IN_STOCK"

    def can_issue(self, part_id: str, work_order: str) -> Tuple[bool, str]:
        prior = self.issues.get(part_id)
        if prior is not None:
            return False, (
                f"实物件 {part_id} 已于第 {prior.beat} 拍经工单 {prior.work_order} "
                f"签发给 {prior.client_class}；重开同号工单查得原始签收，禁止再发"
            )
        if self._stock.get(part_id) != "IN_STOCK":
            return False, f"模拟仓中无待修件 {part_id}"
        return True, ""

    def commit_issue(self, record: IssueRecord) -> None:
        self._stock[record.part_id] = "ISSUED"
        self.issues[record.part_id] = record


# --------------------------------------------------------------------------
# 判定结果
# --------------------------------------------------------------------------
@dataclass(frozen=True)
class Decision:
    status: str
    beat: Optional[int]
    part_id: str
    method: str
    reasons: Tuple[str, ...]
    new_value: Optional[float] = None
    receiving_station: Optional[str] = None
    receiving_shift: Optional[str] = None
    pickup_slip: Optional[PickupSlip] = None
    station_trail: Tuple[str, ...] = ()

    @property
    def ok(self) -> bool:
        return self.status == DELIVERED


@dataclass(frozen=True)
class LatestResult:
    earliest: Optional[int]
    latest: Optional[int]
    deliverable_beats: Tuple[int, ...]
    blocking_status: Optional[str]
    reason: str


# --------------------------------------------------------------------------
# 办件引擎
# --------------------------------------------------------------------------
class RelocationDesk:
    """跨台办件的全部规则与状态（含审计日志、测量位预约、模拟仓）。"""

    def __init__(
        self,
        old_station: Station,
        new_station: Station,
        master_table: MasterTable,
        shifts: Sequence[Shift],
    ) -> None:
        self.old = old_station
        self.new = new_station
        self.master = master_table
        self.shifts = tuple(shifts)
        self.pairings: Dict[str, Pairing] = {}
        self.transfer_slips: Dict[str, TransferSlip] = {}
        self.old_slips: Dict[str, OldPaperSlip] = {}
        self.remeasures: Dict[str, RemeasureRecord] = {}
        self.pickup_slips: Dict[str, PickupSlip] = {}
        self.warehouse = MockWarehouse()
        self.events: List[AuditEvent] = []
        self.invalidated_slips: set = set()
        self._measure_bookings: Dict[int, int] = defaultdict(int)
        self._seq = 0

    # ----- 内部工具 -------------------------------------------------------
    def _next_id(self, prefix: str) -> str:
        self._seq += 1
        return f"{prefix}-{self._seq:03d}"

    def _log(self, document_id: str, beat: int, station_id: str, action: str, **detail) -> None:
        self.events.append(AuditEvent(document_id, beat, station_id, action, dict(detail)))

    def _shift_at(self, station_id: str, beat: int) -> Optional[Shift]:
        for sh in self.shifts:
            if sh.station_id == station_id and sh.on_duty(beat):
                return sh
        return None

    def audit_path(self, document_id: str) -> Tuple[str, ...]:
        """一份存档真正经过的台号（按拍序，相邻同台合并）。"""
        path: List[str] = []
        for ev in sorted(
            (e for e in self.events if e.document_id == document_id),
            key=lambda e: (e.beat, e.station_id),
        ):
            if not path or path[-1] != ev.station_id:
                path.append(ev.station_id)
        return tuple(path)

    # ----- 配对签认 -------------------------------------------------------
    def sign_pairing(
        self,
        part: Part,
        beat: int,
        offset: float,
        slope: float = 1.0,
        valid_from: Optional[int] = None,
        valid_until: Optional[int] = None,
    ) -> Pairing:
        """对同一对象做旧新台配对并签认。两台不同时在用则拒签。"""
        both = self.old.is_open(beat) and self.new.is_open(beat)
        if not both:
            raise RuleError(
                f"第 {beat} 拍两台未同时在用（旧台开放={self.old.is_open(beat)}，"
                f"新台在用={self.new.is_open(beat)}），不得签配对换算"
            )
        if not self.master.has_grade(part.grade):
            raise RuleError(f"档 {part.grade} 无总换算表条目，只能等补证", PENDING_CERT)
        pid = self._next_id("PAIR")
        pairing = Pairing(
            pairing_id=pid,
            part_id=part.part_id,
            batch_id=part.batch_id,
            grade=part.grade,
            old_station=self.old.station_id,
            new_station=self.new.station_id,
            beat=beat,
            offset=offset,
            slope=slope,
            valid_from=self.old.open_from if valid_from is None else valid_from,
            valid_until=self.new.open_until if valid_until is None else valid_until,
            both_stations_in_use=True,
            signed=True,
        )
        self.pairings[pid] = pairing
        # 记录必须指出配对时两台同时在用；两台各留一条痕。
        self._log(pid, beat, self.old.station_id, "pairing-signed",
                 part_id=part.part_id, both_stations_in_use=True)
        self._log(pid, beat, self.new.station_id, "pairing-signed",
                 part_id=part.part_id, both_stations_in_use=True)
        return pairing

    def record_unsigned_attempt(self, part: Part, beat: int, offset: float) -> Pairing:
        """配对时并非两台同在用：允许留记录，但 ``signed=False``，不能用于换算。"""
        both = self.old.is_open(beat) and self.new.is_open(beat)
        pid = self._next_id("PAIR")
        pairing = Pairing(
            pairing_id=pid, part_id=part.part_id, batch_id=part.batch_id,
            grade=part.grade, old_station=self.old.station_id,
            new_station=self.new.station_id, beat=beat, offset=offset, slope=1.0,
            valid_from=beat, valid_until=beat, both_stations_in_use=both, signed=False,
        )
        self.pairings[pid] = pairing
        self._log(pid, beat, self.new.station_id, "pairing-attempt-unsigned",
                 part_id=part.part_id, both_stations_in_use=both)
        return pairing

    def correct_pairing(self, pairing_id: str, beat: int, new_offset: float) -> Pairing:
        """实物配对被更正（如平移 +2 改 +4）：旧件作废，另签一份直接换算。"""
        old = self.pairings[pairing_id]
        fresh = self.sign_pairing(
            Part(old.part_id, old.batch_id, old.grade, 0.0, "?"),
            beat, new_offset, old.slope, old.valid_from, old.valid_until,
        )
        self.pairings[pairing_id] = Pairing(**{**old.__dict__, "superseded_by": fresh.pairing_id})
        return fresh

    def _usable_pairing(self, part: Part, pairing_id: str, beat: int) -> Pairing:
        pairing = self.pairings.get(pairing_id)
        if pairing is None:
            raise RuleError("查无配对签认")
        if pairing.superseded_by is not None:
            raise RuleError(f"配对 {pairing_id} 已被 {pairing.superseded_by} 更正作废")
        if not pairing.signed or not pairing.both_stations_in_use:
            raise RuleError("配对记录未签或配对时两台未同时在用，不得作换算依据")
        if pairing.part_id != part.part_id:
            raise RuleError("配对原件号与本件不符：不得借号")
        if pairing.batch_id != part.batch_id:
            raise RuleError("另一个批次即使长得像也不许借号")
        if pairing.grade != part.grade:
            raise RuleError("档位不符，不得借号")
        if not pairing.in_verification_interval(beat):
            raise RuleError(f"第 {beat} 拍已超出配对校验区间 "
                            f"[{pairing.valid_from}, {pairing.valid_until}]")
        return pairing

    # ----- 纸单制作 -------------------------------------------------------
    def admit_old_paper(self, part: Part, work_order: str) -> OldPaperSlip:
        slip = OldPaperSlip(
            slip_id=self._next_id("OLD"), part_id=part.part_id, batch_id=part.batch_id,
            grade=part.grade, work_order=work_order, origin_slot=part.origin_slot,
            issued_station=self.old.station_id,
        )
        self.old_slips[slip.slip_id] = slip
        self._log(slip.slip_id, self.old.open_until, self.old.station_id,
                 "old-paper-issued", part_id=part.part_id, work_order=work_order)
        return slip

    def make_transfer_slip(
        self, part: Part, beat: int, work_order: str, pairing: Pairing
    ) -> TransferSlip:
        """在旧台依据留档读数开转台联；档外件只能等补证。"""
        if not self.old.is_open(beat):
            raise RuleError(f"旧台第 {beat} 拍已停用，不能在原台制作转台联")
        if not self.master.has_grade(part.grade):
            raise RuleError(f"零件档 {part.grade} 不在可签档内，只能等补证", PENDING_CERT)
        self._usable_pairing(part, pairing.pairing_id, beat)
        slip = TransferSlip(
            slip_id=self._next_id("TRF"), paired_part_id=part.part_id,
            pairing_id=pairing.pairing_id, batch_id=part.batch_id, grade=part.grade,
            work_order=work_order, origin_slot=part.origin_slot,
            archived_reading=part.old_reading, issued_station=self.old.station_id,
            issued_beat=beat,
        )
        self.transfer_slips[slip.slip_id] = slip
        self._log(slip.slip_id, beat, self.old.station_id, "transfer-slip-issued",
                 part_id=part.part_id, pairing_id=pairing.pairing_id,
                 origin_slot=part.origin_slot, archived_reading=part.old_reading)
        return slip

    # ----- 新台补测与测量位 ----------------------------------------------
    def remeasure(self, part: Part, beat: int, value: float) -> RemeasureRecord:
        """新台用自己的尺度现场测量这一件；测量未开放或测量位占满即拒。"""
        if not self.new.measurement_open(beat):
            raise RuleError(
                f"新台测量第 {beat} 拍未开放（开放首拍 {self.new.measure_from}）", HELD
            )
        used = self._measure_bookings[beat]
        if used >= self.new.measure_capacity:
            raise RuleError(
                f"新台第 {beat} 拍测量位已满（{used}/{self.new.measure_capacity}）", HELD
            )
        self._measure_bookings[beat] += 1
        rec = RemeasureRecord(
            record_id=self._next_id("RM"), part_id=part.part_id,
            station_id=self.new.station_id, beat=beat, value=value,
        )
        self.remeasures[rec.record_id] = rec
        self._log(rec.record_id, beat, self.new.station_id, "remeasure",
                 part_id=part.part_id, value=value)
        return rec

    def book_extra_slot_for_replacement(self, beat: int) -> None:
        """更换声称同档的零件：不更新总换算表，但多占一次新台开放时间。"""
        if not self.new.measurement_open(beat):
            raise RuleError("新台测量未开放，无法为换件补位", HELD)
        if self._measure_bookings[beat] >= self.new.measure_capacity:
            raise RuleError("换件补位时新台该拍测量位已满", HELD)
        self._measure_bookings[beat] += 1
        self._log(self._next_id("REPL"), beat, self.new.station_id,
                 "same-grade-replacement-extra-slot")

    def measure_slots_used(self, beat: int) -> int:
        return self._measure_bookings[beat]

    # ----- 交货判定（dry-run 不占库存；request_delivery 才落账） ----------
    def _pick_receiving_station(
        self, consignment: Consignment, beat: int, method: str
    ) -> Optional[Station]:
        if method == METHOD_REMEASURE:
            station = self.new  # 补测件在新台凭已签班次兑现
        else:
            station = None
            for candidate in (self.old, self.new):
                if (
                    consignment.station_allowed(candidate.station_id)
                    and candidate.is_open(beat)
                    and self._shift_at(candidate.station_id, beat) is not None
                ):
                    station = candidate
                    break
        if station is None or not consignment.station_allowed(station.station_id):
            return None
        if not station.is_open(beat):
            return None
        if self._shift_at(station.station_id, beat) is None:
            return None
        return station

    def evaluate(
        self,
        part: Part,
        slip,
        consignment: Consignment,
        arrival_beat: int,
        beat: int,
        method: str,
        remeasure_record: Optional[RemeasureRecord] = None,
    ) -> Decision:
        """按题面闸门逐条判定。硬失败优先于时点问题（BLOCK > EXPIRED > HELD）。"""
        reasons: List[str] = []

        # 1) 新旧料册须同认此件（相似件也不许蒙混）。
        if not part.known_to_both_ledgers():
            reasons.append("新旧料册仅认其中一件：该相似件不认，拦截")
            return Decision(BLOCKED, beat, part.part_id, method, tuple(reasons))

        # 2) 纸单与本件、批次、档、工单的对应关系。
        if method == METHOD_TRANSFER:
            if not isinstance(slip, TransferSlip):
                reasons.append("转台联法须持转台联（对照联）")
                return Decision(BLOCKED, beat, part.part_id, method, tuple(reasons))
            # 先核同批、同档，再核配对原件号：异批/异档件即使长得像也不许借号。
            if slip.batch_id != part.batch_id:
                reasons.append("另一个批次即使长得像也不许借号（异批）")
                return Decision(BLOCKED, beat, part.part_id, method, tuple(reasons))
            if slip.grade != part.grade:
                reasons.append("档位不符，不得借号（异档）")
                return Decision(BLOCKED, beat, part.part_id, method, tuple(reasons))
            if slip.paired_part_id != part.part_id:
                reasons.append("转台联未带本件配对原件号：不得借号")
                return Decision(BLOCKED, beat, part.part_id, method, tuple(reasons))
            try:
                pairing = self._usable_pairing(part, slip.pairing_id, beat)
            except RuleError as exc:
                return Decision(BLOCKED, beat, part.part_id, method, (exc.reason,))
            value = pairing.convert(part.old_reading)
        else:
            if not isinstance(slip, OldPaperSlip):
                reasons.append("补测法须持老量具旧纸单")
                return Decision(BLOCKED, beat, part.part_id, method, tuple(reasons))
            if slip.part_id != part.part_id or slip.batch_id != part.batch_id:
                reasons.append("旧纸单与本件不符：不得借号")
                return Decision(BLOCKED, beat, part.part_id, method, tuple(reasons))
            if remeasure_record is None or remeasure_record.part_id != part.part_id:
                # 重测台注定赶不上委托末拍：等待本身就已过期（按委托末拍判断）。
                if self.new.measure_from > consignment.final_beat:
                    reasons.append(
                        f"重测台第 {self.new.measure_from} 拍才开放测量，晚于交接末拍 "
                        f"{consignment.final_beat}，委托已过期"
                    )
                    return Decision(EXPIRED, beat, part.part_id, method, tuple(reasons))
                # 台未开工而委托仍有效：只是留件等开工；开工后仍无记录才是硬失败。
                if beat >= self.new.measure_from:
                    reasons.append("新台测量已开放，但本件没有现场测量记录")
                    return Decision(BLOCKED, beat, part.part_id, method, tuple(reasons))
                reasons.append(f"重测台第 {self.new.measure_from} 拍才开放测量，先留件等开工")
                return Decision(HELD, beat, part.part_id, method, tuple(reasons))
            if remeasure_record.beat > beat:
                if self.new.measure_from > consignment.final_beat:
                    reasons.append(
                        f"现场测量排在第 {remeasure_record.beat} 拍，晚于交接末拍 "
                        f"{consignment.final_beat}，委托已过期"
                    )
                    return Decision(EXPIRED, beat, part.part_id, method, tuple(reasons))
                reasons.append("现场测量尚未发生，先留件等开工")
                return Decision(HELD, beat, part.part_id, method, tuple(reasons))
            value = remeasure_record.value

        # 3) 工作单必须落对；落错则旧联不再授权交货（dry-run 也记录停用）。
        if slip.work_order != consignment.work_order:
            reasons.append(
                f"成品落错工作单（纸单 {slip.work_order} ≠ 委托 {consignment.work_order}），"
                "旧联不再授权交货"
            )
            self.invalidated_slips.add(slip.slip_id)
            return Decision(BLOCKED, beat, part.part_id, method, tuple(reasons))
        if slip.slip_id in self.invalidated_slips:
            reasons.append("该纸单已被停用授权")
            return Decision(BLOCKED, beat, part.part_id, method, tuple(reasons))

        # 4) 过期优先于时点/台位问题（EXPIRED 优先于 HELD 定性）。
        #    重测法若注定赶不上末拍，按委托末拍判过期；晚于末拍同样过期。
        if method == METHOD_REMEASURE and self.new.measure_from > consignment.final_beat:
            reasons.append(
                f"重测台第 {self.new.measure_from} 拍才开放测量，晚于交接末拍 "
                f"{consignment.final_beat}，委托已过期"
            )
            return Decision(EXPIRED, beat, part.part_id, method, tuple(reasons), new_value=value)
        if beat > consignment.final_beat:
            reasons.append(f"第 {beat} 拍晚于交接末拍 {consignment.final_beat}，已过期")
            return Decision(EXPIRED, beat, part.part_id, method, tuple(reasons), new_value=value)

        # 5) 找一个委托允许、当时开放且有已签班次在岗的台位。
        station = self._pick_receiving_station(consignment, beat, method)
        if station is None:
            reasons.append(f"第 {beat} 拍无委托允许且开放、并有已签班次在岗的台位，柜台留件")
            return Decision(HELD, beat, part.part_id, method, tuple(reasons), new_value=value)
        shift = self._shift_at(station.station_id, beat)
        assert shift is not None

        # 6) 校值必须落在本班准许带内；越带则旧联不再授权（dry-run 也记录停用）。
        if not shift.permits(value):
            reasons.append(
                f"校值 {value:g} 超出本班 {shift.shift_id} 准许范围 "
                f"[{shift.band[0]:g}, {shift.band[1]:g}]，旧联不再授权交货"
            )
            self.invalidated_slips.add(slip.slip_id)
            return Decision(BLOCKED, beat, part.part_id, method, tuple(reasons), new_value=value)

        # 7) 时点：到货、领料窗。
        if beat < arrival_beat:
            reasons.append(f"货车第 {arrival_beat} 拍才到，第 {beat} 拍货未到场，柜台留件")
            return Decision(HELD, beat, part.part_id, method, tuple(reasons), new_value=value)
        if not consignment.in_window(beat):
            reasons.append(
                f"第 {beat} 拍不在领料窗 [{consignment.window_from}, {consignment.window_until}] 内"
            )
            return Decision(HELD, beat, part.part_id, method, tuple(reasons), new_value=value)

        # 8) 模拟仓唯一性：同一实物件不得发两间课室。
        ok, why = self.warehouse.can_issue(part.part_id, consignment.work_order)
        if not ok:
            reasons.append(why)
            return Decision(BLOCKED, beat, part.part_id, method, tuple(reasons), new_value=value)

        # 9) 通过：开提物单（按车辆+到场货件，未逾期，记实交班次）。
        pickup = PickupSlip(
            slip_id=self._next_id("PICK"), consignment_id=consignment.consignment_id,
            work_order=consignment.work_order, vehicle_id=consignment.vehicle_id,
            part_id=part.part_id, beat=beat, receiving_station=station.station_id,
            receiving_shift=shift.shift_id,
        )
        trail = self.audit_path(slip.slip_id) + (station.station_id,)
        return Decision(
            DELIVERED, beat, part.part_id, method, ("按已签班次兑现实件",),
            new_value=value, receiving_station=station.station_id,
            receiving_shift=shift.shift_id, pickup_slip=pickup,
            station_trail=tuple(dict.fromkeys(trail)),
        )

    def request_delivery(
        self,
        part: Part,
        slip,
        consignment: Consignment,
        arrival_beat: int,
        beat: int,
        method: str,
        remeasure_record: Optional[RemeasureRecord] = None,
    ) -> Decision:
        """正式办件：判定通过后提物单落账、模拟仓发货、审计留痕。"""
        decision = self.evaluate(
            part, slip, consignment, arrival_beat, beat, method, remeasure_record
        )
        if decision.status != DELIVERED:
            return decision
        assert decision.pickup_slip is not None
        self.pickup_slips[decision.pickup_slip.slip_id] = decision.pickup_slip
        self.warehouse.commit_issue(
            IssueRecord(
                part_id=part.part_id, work_order=consignment.work_order,
                client_class=consignment.client_class,
                station_id=decision.receiving_station, shift_id=decision.receiving_shift,
                beat=beat,
            )
        )
        self._log(
            slip.slip_id, beat, decision.receiving_station, "delivered",
            part_id=part.part_id, work_order=consignment.work_order,
            vehicle_id=consignment.vehicle_id, shift_id=decision.receiving_shift,
            value=decision.new_value, pickup_slip=decision.pickup_slip.slip_id,
        )
        return decision

    def earliest_and_latest(
        self,
        part: Part,
        slip,
        consignment: Consignment,
        arrival_beat: int,
        method: str,
        remeasure_record: Optional[RemeasureRecord] = None,
    ) -> LatestResult:
        """扫描委托有效期内各拍，求最早/最迟可交拍；无可行拍时给阻断定性。"""
        deliverable: List[int] = []
        # 无可行拍时按“委托内定性优先”排序：硬失败 > 委托内留件 > 委托外过期。
        priority = {BLOCKED: 3, HELD: 2, EXPIRED: 1, PENDING_CERT: 0}
        best: Optional[Decision] = None
        horizon = consignment.final_beat + 1
        for beat in range(0, horizon + 1):
            d = self.evaluate(
                part, slip, consignment, arrival_beat, beat, method, remeasure_record,
            )
            if d.status == DELIVERED:
                deliverable.append(beat)
            elif best is None or priority.get(d.status, -1) > priority.get(best.status, -1):
                best = d
        if deliverable:
            return LatestResult(
                earliest=deliverable[0], latest=deliverable[-1],
                deliverable_beats=tuple(deliverable), blocking_status=None,
                reason=f"可交拍 {deliverable}；最迟第 {deliverable[-1]} 拍（交接末拍约束）",
            )
        assert best is not None
        return LatestResult(
            earliest=None, latest=None, deliverable_beats=(),
            blocking_status=best.status, reason="；".join(best.reasons),
        )

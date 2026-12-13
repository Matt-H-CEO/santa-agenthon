import Gate.Sheet

/-!
# The ELF1 parser (docs/VOCAB.md section 3)

A filter over stdin bytes. It keeps only lines that parse exactly into vocabulary records and
counts every other line as UNREADABLE. It fails closed (no sheet) on a missing or different
header (VERSION_SKEW), a missing END or a wrong count (TRUNCATED), or more than 1,000,000
records (TOO_MANY). Over-long lines are skipped to the next LF without being buffered.

The parser is a state machine fed chunk by chunk (`St.feed`, then `St.eof`). Whatever state it
ends in, the sheet is built by `St.sheet` as a typed `Sheet`, so `gate_closed` and `bits_bound`
hold for every input. That this machine matches the Python stub byte for byte is tested
(vocab/conformance and gate/tests), not proven.
-/

namespace Gate
open Vocab

/-- Look a word up in a vocabulary list. -/
def lookup (ws : List String) (w : String) : Option (Fin ws.length) := ws.finIdxOf? w

inductive Status where
  | ok | truncated | versionSkew | tooMany
  deriving DecidableEq, Repr

def Status.word : Status → String
  | .ok => "OK"
  | .truncated => "TRUNCATED"
  | .versionSkew => "VERSION_SKEW"
  | .tooMany => "TOO_MANY"

/-- The status words are vocab.json's `case_status`, in order: a rename there breaks this build. -/
theorem status_words : [Status.ok, .truncated, .versionSkew, .tooMany].map Status.word = caseStatusWords := rfl

inductive Phase where
  | header
  | body
  /-- A valid `END n` with the right count was read; any byte after it fails closed (TRUNCATED). -/
  | ended
  | done (s : Status)

/-- Counts for one place × kind × how. Bit i of `agents` is set when `agentWords[i]` made a copy
there, and of `clearAgents` when it made a CLEAR one. -/
structure Cell where
  clear : Nat := 0
  masked : Nat := 0
  agents : Nat := 0
  clearAgents : Nat := 0
  deriving Inhabited

/-- The agents charged on a line (VOCAB §6): those with a CLEAR copy there, or every agent present
when the line is MASKED. An agent whose own copies were all masked is never charged because of
another agent's clear copy. -/
def Cell.charged (c : Cell) : Nat := if c.clear > 0 then c.clearAgents else c.agents

def keyCount : Nat := placeWords.length * kindWords.length * howWords.length

structure St where
  phase : Phase := .header
  /-- The current line so far (at most `maxLineBytes`), when it started in an earlier chunk. -/
  carry : ByteArray := .empty
  /-- The current line is already longer than `maxLineBytes`: skip to the next LF. -/
  over : Bool := false
  records : Nat := 0
  unreadable : Nat := 0
  cells : Array Cell := Array.replicate keyCount {}

def St.isDone (st : St) : Bool :=
  match st.phase with
  | .done _ => true
  | _ => false

def St.ended (st : St) : Bool :=
  match st.phase with
  | .ended => true
  | _ => false

def St.status (st : St) : Status :=
  match st.phase with
  | .header => .versionSkew
  | .body => .truncated
  | .ended => .ok
  | .done s => s

def isPrintable (b : UInt8) : Bool := b ≥ 0x20 && b ≤ 0x7e

/-- A line's words, split on single spaces (like Python's `split(" ")`), if it is non-empty and
every byte is printable ASCII. -/
def words? (line : ByteArray) : Option (List String) :=
  if line.size > 0 && line.data.all isPrintable then
    (String.fromUTF8? line).map (·.splitOn " ")
  else none

/-- A decimal with no sign and no leading zero ("0" itself is fine), as Python's `str(n)` writes it. -/
def canonicalNat? (s : String) : Option Nat :=
  if s.isEmpty || !s.all Char.isDigit || (s.length > 1 && s.front == '0') then none
  else some (s.foldl (fun n c => n * 10 + (c.toNat - '0'.toNat)) 0)

def headerBytes : ByteArray := (streamFormat ++ " " ++ vocabId).toUTF8

def cellKey (p : Place) (k : Kind) (h : How) : Nat :=
  (p.val * kindWords.length + k.val) * howWords.length + h.val

/-- One valid F record. -/
def St.addRecord (st : St) (a : Fin agentWords.length) (p : Place) (k : Kind) (h : How)
    (c : Fin copyStateWords.length) : St :=
  let records := st.records + 1
  if records > maxRecords then { st with phase := .done .tooMany }
  else
    let cells := st.cells
    let st := { st with cells := #[], records }
    let bit := 1 <<< a.val
    let cells := cells.modify (cellKey p k h) fun cell =>
      let cell := { cell with agents := cell.agents ||| bit }
      if c.val == clearIdx then { cell with clear := cell.clear + 1, clearAgents := cell.clearAgents ||| bit }
      else { cell with masked := cell.masked + 1 }
    { st with cells }

/-- One more UNREADABLE line. -/
def St.bad (st : St) : St := { st with unreadable := st.unreadable + 1 }

/-- One whole line (`none`: over-long, or cut off by the end of input). -/
def St.onLine (st : St) (line : Option ByteArray) : St :=
  match st.phase with
  | .done _ => st
  | .ended => { st with phase := .done .truncated }
  | .header =>
    match line with
    | some l => if l.data == headerBytes.data then { st with phase := .body }
                else { st with phase := .done .versionSkew }
    | none => { st with phase := .done .versionSkew }
  | .body =>
    match line.bind words? with
    | some ["F", a, p, k, h, c] =>
      match lookup agentWords a, lookup placeWords p, lookup kindWords k, lookup howWords h,
          lookup copyStateWords c with
      | some a, some p, some k, some h, some c => st.addRecord a p k h c
      | _, _, _, _, _ => st.bad
    | some ["END", n] =>
      match canonicalNat? n with
      | some n =>
        if n ≤ maxRecords then
          { st with phase := if n == st.records then .ended else .done .truncated }
        else st.bad
      | none => st.bad
    | _ => st.bad

/-- Feed one chunk of stdin. Lines may span chunks; an over-long line is never buffered. Any byte
after the END line, in this chunk or a later one, fails closed. -/
def St.feed (st0 : St) (chunk : ByteArray) : St := Id.run do
  let mut st := st0
  let mut start := 0
  for i in [0:chunk.size] do
    if chunk[i]! == 10 then
      if st.isDone || st.ended then break
      let line :=
        if st.over || st.carry.size + (i - start) > maxLineBytes then none
        else some (st.carry ++ chunk.extract start i)
      st := { st.onLine line with carry := .empty, over := false }
      start := i + 1
  -- The one rule for bytes after END: any byte left from `start` on (a later chunk starts at 0).
  if st.ended then
    if start < chunk.size then st := { st with phase := .done .truncated }
  else if !st.isDone then
    if st.over || st.carry.size + (chunk.size - start) > maxLineBytes then
      st := { st with carry := .empty, over := true }
    else
      st := { st with carry := st.carry ++ chunk.extract start chunk.size }
  return st

/-- End of input: a last line with no LF is not a valid line. -/
def St.eof (st : St) : St :=
  if !st.isDone && (st.over || st.carry.size > 0) then
    { st.onLine none with carry := .empty, over := false }
  else st

/-- The whole input at once (tests and proofs use this; the binary feeds chunks). -/
def St.ofBytes (input : ByteArray) : St := ((({} : St)).feed input).eof

/-! ## From counts to lines -/

def toBand (i : Nat) : Option Band := if h : i < bandWords.length then some ⟨i, h⟩ else none

/-- Band of one line: MASKED only when every copy was masked; otherwise by CLEAR count. -/
def bandOf (clear masked : Nat) : Option Band :=
  if clear == 0 then (if masked > 0 then toBand maskedBandIdx else none)
  else
    (bandThresholds.find? fun (_, lo, hi) => lo ≤ clear && hi.all (clear ≤ ·)).bind
      fun t => toBand t.1

/-- Every line that has at least one copy, in vocabulary order (place, then kind, then how), with
The bits of the agents charged on it. -/
def St.present (st : St) : List (Line × Nat) :=
  (List.finRange placeWords.length).flatMap fun p =>
    (List.finRange kindWords.length).flatMap fun k =>
      (List.finRange howWords.length).filterMap fun h =>
        let cell := st.cells[cellKey p k h]!
        (bandOf cell.clear cell.masked).map fun b => ({ place := p, kind := k, how := h, band := b }, cell.charged)

def sevRank (b : Band) : Nat := severityRank.getD b.val severityRank.length

/-- Keep the 16 most severe lines (ties by vocabulary order: `present` is in that order and the
sort is stable). Returns the kept lines and the overflow lines, each back in vocabulary order. -/
def selectLines (present : List (Line × Nat)) : List (Line × Nat) × List (Line × Nat) :=
  let ranked := present.mergeSort fun x y => sevRank x.1.band ≤ sevRank y.1.band
  let byKey := fun (x y : Line × Nat) => decide (cellKey x.1.place x.1.kind x.1.how ≤ cellKey y.1.place y.1.kind y.1.how)
  ((ranked.take maxLines).mergeSort byKey, (ranked.drop maxLines).mergeSort byKey)

def mkSheet (mode : Mode) (replay : List Replay) (lines : List Line) : Sheet where
  mode := mode
  lines := lines.take maxLines
  replay := replay.take maxReplay
  lines_le := List.length_take_le _ _
  replay_le := List.length_take_le _ _

/-- One selection gives both the sheet the binary prints and the case file's kept and overflow
lines. Whatever state the parser ended in, the sheet is a typed `Sheet`. -/
def St.sheetAndCase (st : St) (mode : Mode) (replay : List Replay) :
    Sheet × List (Line × Nat) × List (Line × Nat) :=
  let (kept, overflow) := selectLines st.present
  (mkSheet mode replay (kept.map Prod.fst), kept, overflow)

/-- The sheet the binary prints (`cmdSheet` prints `(st.sheetAndCase mode replay).1`). -/
def St.sheet (st : St) (mode : Mode) (replay : List Replay) : Sheet := (st.sheetAndCase mode replay).1

/-- **gate_closed, for every input**: the tokens the binary prints come from `St.sheet`, and every
one is allowed, whatever bytes went in. -/
theorem gate_closed_input (input : ByteArray) (mode : Mode) (replay : List Replay) :
    ∀ row ∈ ((St.ofBytes input).sheet mode replay).rows, ∀ t ∈ row, t ∈ allowed :=
  gate_closed _

/-- **bits_bound, for every input**. -/
theorem bits_bound_input (input : ByteArray) (mode : Mode) (replay : List Replay) :
    ((St.ofBytes input).sheet mode replay).code < 2 ^ bitsBound :=
  bits_bound _

end Gate

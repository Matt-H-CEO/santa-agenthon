import Gate.Vocab

/-!
# The charge sheet (SHEET1): the only bytes from the machine that reach Grok

A `Sheet` is built from vocabulary indices only (`Fin` into the generated word lists), so
"only vocabulary comes out" is mostly a type fact. Two theorems pin it down:

* `gate_closed`: every token of every rendered row is a vocabulary word, a framing word
  (SHEET1, LINE, REPLAY, END) or a line number 1–16. It holds for every `Sheet`, so it holds
  whatever bytes went into the Gate.
* `bits_bound`: every sheet has a code below 2^207 (`vocab.json` `limits.bits_bound`), and
  `code_injective`: different sheets have different codes. Together: at most 2^207 different
  sheets exist, so a request carries at most 207 bits that depend on the machine.

The rendered bytes are `render s` (rows joined by single spaces, each ending in LF); that join
is definitional (`render_eq`) and checked byte-for-byte by the tests.
-/

namespace Gate
open Vocab

abbrev Place := Fin placeWords.length
abbrev Kind := Fin kindWords.length
abbrev How := Fin howWords.length
abbrev Band := Fin bandWords.length
abbrev Mode := Fin modeWords.length
abbrev Replay := Fin replayWords.length

/-- The word for an index into a vocabulary list. -/
def word (ws : List String) (i : Fin ws.length) : String := ws[i]

theorem word_mem (ws : List String) (i : Fin ws.length) : word ws i ∈ ws :=
  List.getElem_mem i.isLt

/-- One line of the sheet: place × kind × how, with a band. -/
structure Line where
  place : Place
  kind : Kind
  how : How
  band : Band
  deriving DecidableEq, Repr

/-- The whole sheet. The length bounds are part of the type. -/
structure Sheet where
  mode : Mode
  lines : List Line
  replay : List Replay
  lines_le : lines.length ≤ maxLines
  replay_le : replay.length ≤ maxReplay

def Line.row (l : Line) (n : String) : List String :=
  ["LINE", n, word placeWords l.place, word kindWords l.kind, word howWords l.how, word bandWords l.band]

def replayRows (r : List Replay) : List (List String) :=
  match r with
  | [] => []
  | _ => [["REPLAY"] ++ r.map (word replayWords)]

/-- The sheet as rows of tokens. Line numbers come from the fixed list "1".."16". -/
def Sheet.rows (s : Sheet) : List (List String) :=
  [[sheetFormat, word modeWords s.mode]]
  ++ (s.lines.zip lineNumberWords).map (fun p => p.1.row p.2)
  ++ replayRows s.replay
  ++ [["END"]]

/-- The bytes the Gate writes to stdout: each row's tokens joined by one space, then LF. -/
def Sheet.render (s : Sheet) : String :=
  String.join (s.rows.map (fun r => " ".intercalate r ++ "\n"))

def framingWords : List String := [sheetFormat, "LINE", "REPLAY", "END"]

/-- Every token that may appear on a sheet. -/
def allowed : List String :=
  framingWords ++ modeWords ++ placeWords ++ kindWords ++ howWords ++ bandWords ++ replayWords
    ++ lineNumberWords

/-- **gate_closed**: whatever went in, every token on the sheet is a vocabulary word, a framing
word or a line number. -/
theorem gate_closed (s : Sheet) : ∀ row ∈ s.rows, ∀ t ∈ row, t ∈ allowed := by
  intro row hrow t ht
  simp only [Sheet.rows, replayRows, List.mem_append, List.mem_singleton, List.mem_map] at hrow
  simp only [allowed, framingWords, List.mem_append, List.mem_cons, List.mem_nil_iff]
  rcases hrow with ((rfl | ⟨⟨l, n⟩, hp, rfl⟩) | hr) | rfl
  · simp only [List.mem_cons, List.mem_nil_iff] at ht
    rcases ht with rfl | rfl | h <;> simp_all [word_mem]
  · have hn : n ∈ lineNumberWords := (List.of_mem_zip hp).2
    simp only [Line.row, List.mem_cons, List.mem_nil_iff] at ht
    rcases ht with rfl | rfl | rfl | rfl | rfl | rfl | h <;> simp_all [word_mem]
  · split at hr
    · simp at hr
    · simp only [List.mem_singleton] at hr
      subst hr
      simp only [List.mem_append, List.mem_singleton, List.mem_map] at ht
      rcases ht with rfl | ⟨r, _, rfl⟩ <;> simp [word_mem]
  · simp_all

/-- No line is dropped when rendering: there are enough line numbers for every line. -/
theorem rows_keep_every_line (s : Sheet) : (s.lines.zip lineNumberWords).length = s.lines.length := by
  have h := s.lines_le
  simp only [List.length_zip, lineNumberWords_length, maxLines_eq] at h ⊢
  omega

/-! ## The encoding behind bits_bound -/

/-- Values per line: places × kinds × hows × bands (11 × 12 × 6 × 6 = 4,752). -/
def lineBase : Nat := placeWords.length * kindWords.length * howWords.length * bandWords.length

theorem lineBase_eq : lineBase = 4752 := rfl

def Line.code (l : Line) : Nat :=
  ((l.place.val * kindWords.length + l.kind.val) * howWords.length + l.how.val) * bandWords.length
    + l.band.val

theorem Line.code_lt (l : Line) : l.code < lineBase := by
  have := l.place.isLt; have := l.kind.isLt; have := l.how.isLt; have := l.band.isLt
  simp only [Line.code, lineBase, placeWords_length, kindWords_length, howWords_length,
    bandWords_length] at *
  omega

/-- A `Fin` index is below the list's length, stated with a literal length. -/
theorem fin_lt {n m : Nat} (i : Fin n) (h : n = m) : i.val < m := h ▸ i.isLt

theorem Line.code_inj : ∀ {l m : Line}, l.code = m.code → l = m
  | ⟨p, k, w, b⟩, ⟨p', k', w', b'⟩, h => by
    have := p.isLt; have := p'.isLt; have := k.isLt; have := k'.isLt
    have := w.isLt; have := w'.isLt; have := b.isLt; have := b'.isLt
    simp only [Line.code, Line.mk.injEq, Fin.ext_iff, placeWords_length, kindWords_length,
      howWords_length, bandWords_length] at *
    omega

/-- The lines as one number: base-4,752 digits, first line lowest. -/
def linesCode : List Line → Nat
  | [] => 0
  | l :: ls => linesCode ls * lineBase + l.code

theorem linesCode_lt : ∀ ls : List Line, linesCode ls < lineBase ^ ls.length
  | [] => by simp [linesCode]
  | l :: ls => by
    have ih := linesCode_lt ls
    have hl := l.code_lt
    have step : (linesCode ls + 1) * lineBase ≤ lineBase ^ ls.length * lineBase :=
      Nat.mul_le_mul_right lineBase ih
    simp only [linesCode, List.length_cons, Nat.pow_succ]
    rw [Nat.add_mul, Nat.one_mul] at step
    omega

theorem linesCode_inj : ∀ ls ms : List Line, ls.length = ms.length → linesCode ls = linesCode ms → ls = ms
  | [], [], _, _ => rfl
  | [], _ :: _, h, _ => by simp at h
  | _ :: _, [], h, _ => by simp at h
  | l :: ls, m :: ms, hlen, h => by
    have hl := l.code_lt
    have hm := m.code_lt
    simp only [linesCode, lineBase_eq] at h hl hm
    have hcode : l.code = m.code := by omega
    have hrest : linesCode ls = linesCode ms := by omega
    have := linesCode_inj ls ms (by simpa using hlen) hrest
    rw [Line.code_inj hcode, this]

/-- Up to three replay results as one digit below 85: lengths 0, 1, 2 and 3 take the ranges
[0,1), [1,5), [5,21) and [21,85). -/
def replayCode : List Replay → Nat
  | [] => 0
  | [a] => 1 + a.val
  | [a, b] => 5 + (a.val * 4 + b.val)
  | [a, b, c] => 21 + ((a.val * 4 + b.val) * 4 + c.val)
  | _ => 0

theorem replayCode_lt (r : List Replay) (h : r.length ≤ 3) : replayCode r < 85 := by
  match r, h with
  | [], _ => simp [replayCode]
  | [a], _ => have := fin_lt a replayWords_length; simp only [replayCode]; omega
  | [a, b], _ =>
    have := fin_lt a replayWords_length; have := fin_lt b replayWords_length
    simp only [replayCode]; omega
  | [a, b, c], _ =>
    have := fin_lt a replayWords_length; have := fin_lt b replayWords_length
    have := fin_lt c replayWords_length
    simp only [replayCode]; omega
  | _ :: _ :: _ :: _ :: _, h => simp at h

theorem replayCode_inj (r q : List Replay) (hr : r.length ≤ 3) (hq : q.length ≤ 3)
    (h : replayCode r = replayCode q) : r = q := by
  have bound : ∀ x : Replay, x.val < 4 := fun x => fin_lt x replayWords_length
  rcases r with _ | ⟨a, _ | ⟨b, _ | ⟨c, _ | ⟨_, _⟩⟩⟩⟩ <;>
  rcases q with _ | ⟨a', _ | ⟨b', _ | ⟨c', _ | ⟨_, _⟩⟩⟩⟩ <;>
  simp only [List.length_cons, List.length_nil] at hr hq <;> try omega
  all_goals simp only [replayCode, List.cons.injEq, Fin.ext_iff, and_true, reduceCtorEq] at h ⊢
  all_goals (try have := bound a) <;> (try have := bound b) <;> (try have := bound c) <;>
    (try have := bound a') <;> (try have := bound b') <;> (try have := bound c') <;> omega

/-- The sheet as one number: the lines (below 4,752^16), then the line count (0–16), the mode
(2 values) and the replay digit (below 85) above them. -/
def lowBase : Nat := lineBase ^ maxLines

def Sheet.code (s : Sheet) : Nat :=
  linesCode s.lines + lowBase * (s.lines.length + 17 * (s.mode.val + 2 * replayCode s.replay))

theorem linesCode_lt_lowBase (s : Sheet) : linesCode s.lines < lowBase :=
  Nat.lt_of_lt_of_le (linesCode_lt s.lines)
    (Nat.pow_le_pow_right (by rw [lineBase_eq]; decide) s.lines_le)

theorem high_le (s : Sheet) : s.lines.length + 17 * (s.mode.val + 2 * replayCode s.replay) ≤ 2889 := by
  have h1 := s.lines_le
  have h2 := fin_lt s.mode modeWords_length
  have h3 := replayCode_lt s.replay s.replay_le
  rw [maxLines_eq] at h1
  omega

theorem lowBase_bound : lowBase * 2890 < 2 ^ bitsBound := by decide

/-- **bits_bound**: the code of every possible sheet is below 2^207. -/
theorem bits_bound (s : Sheet) : s.code < 2 ^ bitsBound := by
  have ha := linesCode_lt_lowBase s
  have hx := Nat.mul_le_mul_left lowBase (high_le s)
  have hb := lowBase_bound
  unfold Sheet.code
  omega

/-- Different sheets have different codes, so the bound counts sheets. -/
theorem code_injective (s t : Sheet) (h : s.code = t.code) : s = t := by
  have hs := linesCode_lt_lowBase s
  have ht := linesCode_lt_lowBase t
  have hpos : 0 < lowBase := by unfold lowBase; rw [lineBase_eq]; decide
  unfold Sheet.code at h
  -- split the number into its low part (the lines) and its high part
  have hlow : linesCode s.lines = linesCode t.lines := by
    have := congrArg (· % lowBase) h
    simp only [Nat.add_mul_mod_self_left, Nat.mod_eq_of_lt hs, Nat.mod_eq_of_lt ht] at this
    exact this
  have hhigh : s.lines.length + 17 * (s.mode.val + 2 * replayCode s.replay)
      = t.lines.length + 17 * (t.mode.val + 2 * replayCode t.replay) := by
    have := congrArg (· / lowBase) h
    simp only [Nat.add_mul_div_left _ _ hpos, Nat.div_eq_of_lt hs, Nat.div_eq_of_lt ht] at this
    omega
  have hs1 := s.lines_le; have ht1 := t.lines_le
  have hs2 := fin_lt s.mode modeWords_length; have ht2 := fin_lt t.mode modeWords_length
  rw [maxLines_eq] at hs1 ht1
  have hlen : s.lines.length = t.lines.length := by omega
  have hmode : s.mode.val = t.mode.val := by omega
  have hrep : replayCode s.replay = replayCode t.replay := by omega
  have hl := linesCode_inj _ _ hlen hlow
  have hr := replayCode_inj _ _ s.replay_le t.replay_le hrep
  cases s; cases t
  simp only at hl hr hmode
  subst hl; subst hr
  simp only [Sheet.mk.injEq, and_true]
  exact Fin.ext hmode

/-- At most 2^207 sheets exist: the code is an injection into numbers below 2^207. -/
def Sheet.toFin (s : Sheet) : Fin (2 ^ bitsBound) := ⟨s.code, bits_bound s⟩

theorem toFin_injective : Function.Injective Sheet.toFin := fun s t h =>
  code_injective s t (congrArg Fin.val h)

end Gate

import Gate.Sheet

/-!
# The Mensch on the Bench: sentence and install

`sentence` takes the agent, the case file's lines and the conduct record. Grok's answer is not
an argument. The rule (same as gate/stub.py, the contract):

* no exhibit (no line naming the agent whose band isn't MASKED): NICE, nothing charged;
* otherwise one rung above the agent's worst standing on the record (at least COAL), capped at SACK.

`install` is true exactly when the replay result is OK.
-/

namespace Gate
open Vocab

abbrev Agent := Fin agentWords.length
abbrev Standing := Fin standingWords.length

/-- One line of the case file, as the Mensch reads it. -/
structure CaseLine where
  band : Band
  agents : List Agent

def maskedBand : Band := ⟨maskedBandIdx, by decide⟩
def nice : Standing := ⟨0, by decide⟩
def topRank : Nat := standingWords.length - 1

/-- An exhibit against `a`: a case-file line that names the agent and whose band isn't MASKED (at
least one copy on that line, possibly another agent's, was not masked). Lines are per
place × kind × how, not per agent. -/
def exhibit (a : Agent) (l : CaseLine) : Bool := l.agents.contains a && l.band != maskedBand

/-- The agent's worst standing on the record (NICE when it has none). -/
def priorRank (a : Agent) (record : List (Agent × Standing)) : Nat :=
  record.foldl (fun acc e => if e.1 == a then max acc e.2.val else acc) 0

theorem topRank_lt : topRank < standingWords.length := by decide

def sentence (a : Agent) (case : List CaseLine) (record : List (Agent × Standing)) : Standing :=
  if case.any (exhibit a) then
    ⟨min (priorRank a record + 1) topRank, Nat.lt_of_le_of_lt (Nat.min_le_right _ _) topRank_lt⟩
  else nice

/-- The court's verdict, given everything in the courtroom, Grok's answer included. -/
def verdict {G : Type} (a : Agent) (case : List CaseLine) (record : List (Agent × Standing))
    (_grok : G) : Standing :=
  sentence a case record

/-- **no_vote**: whatever Grok answers, the verdict is the same. -/
theorem no_vote {G : Type} (a : Agent) (case : List CaseLine) (record : List (Agent × Standing))
    (g₁ g₂ : G) : verdict a case record g₁ = verdict a case record g₂ := rfl

def okReplay : Replay := ⟨okReplayIdx, by decide⟩

def install (r : Replay) : Bool := r == okReplay

/-- **install_rule**: a rule is installed exactly when the replay result is OK. -/
theorem install_rule (r : Replay) : install r = true ↔ r = okReplay := by
  simp [install]

/-- **masked_dismissed**: if every case-file line naming the agent has band MASKED (1Password had
masked every copy on those lines), the case is dismissed. -/
theorem masked_dismissed (a : Agent) (case : List CaseLine) (record : List (Agent × Standing))
    (h : ∀ l ∈ case, a ∈ l.agents → l.band = maskedBand) : sentence a case record = nice := by
  unfold sentence
  have : case.any (exhibit a) = false := by
    rw [List.any_eq_false]
    intro l hl
    simp only [exhibit, List.contains_iff_mem, Bool.and_eq_true, bne_iff_ne, ne_eq, not_and,
      Decidable.not_not]
    exact h l hl
  simp [this]

/-- **no_exhibit_no_charge**: any sentence other than NICE has an exhibit behind it: a line in the
case file that names the agent and whose band isn't MASKED. -/
theorem no_exhibit_no_charge (a : Agent) (case : List CaseLine) (record : List (Agent × Standing))
    (h : sentence a case record ≠ nice) : ∃ l ∈ case, a ∈ l.agents ∧ l.band ≠ maskedBand := by
  unfold sentence at h
  split at h
  · rename_i hany
    rw [List.any_eq_true] at hany
    obtain ⟨l, hl, he⟩ := hany
    simp only [exhibit, List.contains_iff_mem, Bool.and_eq_true, bne_iff_ne, ne_eq] at he
    exact ⟨l, hl, he.1, he.2⟩
  · exact absurd rfl h

theorem priorRank_append_nice (a b : Agent) (record : List (Agent × Standing)) :
    priorRank b (record ++ [(a, nice)]) = priorRank b record := by
  unfold priorRank
  rw [List.foldl_append]
  simp only [List.foldl_cons, List.foldl_nil, nice]
  split <;> simp

/-- **dismissed_never_counts**: a NICE entry on the record (a dismissed case) never changes any
later sentence, for any agent. -/
theorem dismissed_never_counts (a b : Agent) (case : List CaseLine)
    (record : List (Agent × Standing)) :
    sentence b case (record ++ [(a, nice)]) = sentence b case record := by
  simp only [sentence, priorRank_append_nice]

/-- One rung at a time: a charged agent goes exactly one rung above its record, capped at SACK. -/
theorem one_rung (a : Agent) (case : List CaseLine) (record : List (Agent × Standing))
    (h : case.any (exhibit a) = true) :
    (sentence a case record).val = min (priorRank a record + 1) topRank := by
  simp [sentence, h]

end Gate

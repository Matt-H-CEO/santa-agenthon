import Gate.Parse
import Gate.Mensch

/-!
# The case file (local only, never sent): `scene-out/case.json`

Written byte for byte as Python's `json.dumps(case, indent=1) + "\n"` writes it, so the stub and
The Lean Gate produce identical files (checked by gate/tests). Every string in it is a
vocabulary word, so nothing needs escaping.
-/

namespace Gate
open Vocab

def jstr (s : String) : String := "\"" ++ s ++ "\""

/-- The agent words whose bit is set, sorted as Python's `sorted()` sorts strings. -/
def agentRefs (bits : Nat) : List String :=
  let ws := (List.finRange agentWords.length).filterMap fun a =>
    if bits.testBit a.val then some (word agentWords a) else none
  ws.mergeSort

/-- One case-file line; `n` is its number on the sheet (overflow lines have none). -/
def caseLineJson (n : Option Nat) (l : Line) (bits : Nat) : String :=
  let refs := agentRefs bits
  "  {\n" ++
  (n.map (fun n => s!"   \"n\": {n},\n")).getD "" ++
  s!"   \"place\": {jstr (word placeWords l.place)},\n" ++
  s!"   \"kind\": {jstr (word kindWords l.kind)},\n" ++
  s!"   \"how\": {jstr (word howWords l.how)},\n" ++
  s!"   \"band\": {jstr (word bandWords l.band)},\n" ++
  (if refs.isEmpty then "   \"agent_refs\": []\n"
   else "   \"agent_refs\": [\n" ++ ",\n".intercalate (refs.map fun r => "    " ++ jstr r) ++ "\n   ]\n") ++
  "  }"

def jsonArray (key : String) (items : List String) : String :=
  if items.isEmpty then s!" {jstr key}: [],\n"
  else s!" {jstr key}: [\n" ++ ",\n".intercalate items ++ "\n ],\n"

def caseJson (mode status : String) (lines overflow : List (Line × Nat)) (unreadable : Nat) : String :=
  "{\n" ++
  " \"v\": 1,\n" ++
  s!" \"mode\": {jstr mode},\n" ++
  s!" \"status\": {jstr status},\n" ++
  jsonArray "lines" ((lines.zipIdx 1).map fun ((l, bits), n) => caseLineJson (some n) l bits) ++
  s!" \"overflow\": {overflow.length},\n" ++
  jsonArray "overflow_lines" (overflow.map fun (l, bits) => caseLineJson none l bits) ++
  s!" \"unreadable\": {unreadable}\n" ++
  "}\n"

end Gate

/-! ## Reading the case file back (for `gate sentence`)

A strict reader for the JSON subset the case file uses: objects, arrays, strings with no escapes,
non-negative integers. Anything else is refused, and `gate sentence` exits 65. -/

namespace Gate.CaseRead

inductive J where
  | obj (kvs : List (String × J))
  | arr (xs : List J)
  | str (s : String)
  | num (n : Nat)
  deriving Inhabited

abbrev P := StateT (List Char) (Except String)

def ws : P Unit := modify (·.dropWhile fun c => c == ' ' || c == '\n' || c == '\t' || c == '\r')

def expect (c : Char) : P Unit := do
  ws
  match (← get) with
  | d :: rest => if d == c then set rest else throw s!"expected {c}"
  | [] => throw s!"expected {c}"

def str : P String := do
  expect '"'
  let cs ← get
  let s := cs.takeWhile fun c => c != '"' && c != '\\' && c.toNat ≥ 0x20
  match cs.drop s.length with
  | '"' :: rest => set rest; return String.ofList s
  | _ => throw "string"

def num : P Nat := do
  let cs ← get
  let ds := cs.takeWhile Char.isDigit
  let some n := canonicalNat? (String.ofList ds) | throw "number"
  set (cs.drop ds.length)
  return n

partial def value : P J := do
  ws
  match (← get) with
  | '{' :: rest =>
    set rest
    ws
    if (← get).head? == some '}' then
      modify List.tail
      return .obj []
    let mut kvs : Array (String × J) := #[]
    repeat
      let k ← str
      if kvs.any (·.1 == k) then throw "duplicate key"  -- json.loads would keep the last one
      expect ':'
      let v ← value
      kvs := kvs.push (k, v)
      ws
      match (← get) with
      | ',' :: r => set r
      | '}' :: r => set r; break
      | _ => throw "object"
    return .obj kvs.toList
  | '[' :: rest =>
    set rest
    ws
    if (← get).head? == some ']' then
      modify List.tail
      return .arr []
    let mut xs : Array J := #[]
    repeat
      let v ← value
      xs := xs.push v
      ws
      match (← get) with
      | ',' :: r => set r
      | ']' :: r => set r; break
      | _ => throw "array"
    return .arr xs.toList
  | '"' :: _ => return .str (← str)
  | _ => return .num (← num)

def parse (text : String) : Except String J := do
  let (v, rest) ← (do let v ← value; ws; pure v).run text.toList
  if rest.isEmpty then pure v else throw "trailing bytes"

def J.field (j : J) (k : String) : Except String J :=
  match j with
  | .obj kvs => match kvs.lookup k with
    | some v => pure v
    | none => throw s!"no {k}"
  | _ => throw "not an object"

def J.asArr : J → Except String (List J)
  | .arr xs => pure xs
  | _ => throw "not an array"

def J.asStr : J → Except String String
  | .str s => pure s
  | _ => throw "not a string"

def J.asNat : J → Except String Nat
  | .num n => pure n
  | _ => throw "not a number"

/-- The Mensch's view of a case file: each line's band and charged agents, from `lines` and
`overflow_lines` both (VOCAB §6). Unknown words are refused. -/
def caseLines (text : String) : Except String (List CaseLine) := do
  let j ← parse text
  if (← (← j.field "v").asNat) != 1 then throw "case file version"
  let lines ← (← j.field "lines").asArr
  let overflow ← (← j.field "overflow_lines").asArr
  (lines ++ overflow).mapM fun l => do
    let b ← (← l.field "band").asStr
    let some band := lookup Vocab.bandWords b | throw "band"
    let refs ← (← l.field "agent_refs").asArr
    let agents ← refs.mapM fun r => do
      let s ← r.asStr
      let some ag := lookup Vocab.agentWords s | throw "agent_ref"
      pure ag
    pure { band, agents }

end Gate.CaseRead

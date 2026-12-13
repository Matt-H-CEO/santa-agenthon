import Gate

/-!
# `gate`: the Gate and the Mensch, one binary (docs/VOCAB.md section 6)

  gate sheet --mode HOLIDAY|MONDAY [--replay R1,R2,R3] --case <path>   stdin ELF1, stdout SHEET1
  gate install <RESULT>                                                  exit 0 install, 1 not
  gate sentence <agent_ref> --case <path> --record <path>                prints one standing

Unknown flag or non-vocabulary argument: exit 64, nothing on stdout. Bad data or framing: exit 65.
The IO here is tested, not proven: what it prints on success is `Sheet.render` of a typed sheet.
-/

open Gate Gate.Vocab

def usage (msg : String) : IO UInt32 := do
  IO.eprintln s!"gate: {msg}"
  return exitUsage

def dataError (msg : String) : IO UInt32 := do
  IO.eprintln s!"gate: {msg}"
  return exitData

def hex (bs : ByteArray) : String :=
  bs.foldl (fun s b => s ++ (if b < 16 then "0" else "") ++ String.ofList (Nat.toDigits 16 b.toNat)) ""

/-- Write a file whole: a new temporary file with an unguessable name in the same folder, created
O_EXCL (`.writeNew`) and made private (0600) before anything is written, then renamed over the
target, and removed if anything fails. Lean core has no fchmod, so the chmod is by path; swapping
The entry in between needs write access to the case folder, which only the user's own processes
have, and they can already rewrite the case file itself. -/
def writePrivate (path : System.FilePath) (text : String) : IO Unit := do
  if let some parent := path.parent then
    if parent.toString != "" then IO.FS.createDirAll parent
  let tmp : System.FilePath := s!"{path}.{hex (← IO.getRandomBytes 8)}.tmp"
  let h ← IO.FS.Handle.mk tmp .writeNew
  try
    IO.setAccessRights tmp { user := { read := true, write := true } }
    h.putStr text
    h.flush
    IO.FS.rename tmp path
  catch e =>
    try IO.FS.removeFile tmp catch _ => pure ()
    throw e

/-! ## gate sheet -/

structure SheetArgs where
  mode : Option Mode := none
  replay : List Replay := []
  case : Option System.FilePath := none

def parseReplay (s : String) : Option (List Replay) :=
  let parts := s.splitOn ","
  if parts.length > maxReplay then none else parts.mapM (lookup replayWords)

def parseSheetArgs : List String → SheetArgs → Option SheetArgs
  | [], acc => some acc
  | "--mode" :: m :: rest, acc =>
    (lookup modeWords m).bind fun md => parseSheetArgs rest { acc with mode := some md }
  | "--replay" :: r :: rest, acc =>
    (parseReplay r).bind fun rs => parseSheetArgs rest { acc with replay := rs }
  | "--case" :: c :: rest, acc => parseSheetArgs rest { acc with case := some c }
  | _, _ => none

partial def readLoop (h : IO.FS.Stream) (st : St) : IO St := do
  if st.isDone then return st
  let chunk ← h.read 65536
  if chunk.isEmpty then return st.eof
  readLoop h (st.feed chunk)

def cmdSheet (args : List String) : IO UInt32 := do
  let some a := parseSheetArgs args {} | usage "bad argument"
  let (some mode, some casePath) := (a.mode, a.case) | usage "sheet needs --mode and --case"
  let st ← readLoop (← IO.getStdin) {}
  let modeWord := word modeWords mode
  let (sheet, kept, overflow) := st.sheetAndCase mode a.replay
  match st.status with
  | .ok =>
    writePrivate casePath (caseJson modeWord Status.ok.word kept overflow st.unreadable)
    let out ← IO.getStdout
    out.putStr sheet.render
    out.flush
    return exitOk
  | s =>
    writePrivate casePath (caseJson modeWord s.word [] [] st.unreadable)
    dataError s!"fail closed: {s.word}"

/-! ## gate install -/

def cmdInstall (args : List String) : IO UInt32 := do
  match args with
  | [r] =>
    match lookup replayWords r with
    | some r => return if install r then exitOk else exitNotInstalled
    | none => usage "install needs one replay result"
  | _ => usage "install needs one replay result"

/-! ## gate sentence -/

/-- Record lines `S <agent_ref> <standing>`; anything else is ignored. -/
def recordOf (bs : ByteArray) : List (Agent × Standing) :=
  (bs.data.toList.splitOn 10).filterMap fun line =>
    match words? line.toByteArray with
    | some ["S", a, s] => do
      let a ← lookup agentWords a
      let s ← lookup standingWords s
      pure (a, s)
    | _ => none

def cmdSentence (args : List String) : IO UInt32 := do
  match args with
  | [a, "--case", casePath, "--record", recordPath] =>
    let some agent := lookup agentWords a | usage "sentence <agent_ref> --case <path> --record <path>"
    let caseText ← try IO.FS.readFile casePath catch _ => return (← dataError "cannot read the case file")
    let case ← match CaseRead.caseLines caseText with
      | .ok c => pure c
      | .error _ => return (← dataError "bad case file")
    let record ← if ← System.FilePath.pathExists recordPath then
        pure (recordOf (← IO.FS.readBinFile recordPath))
      else pure []
    let out ← IO.getStdout
    out.putStrLn (word standingWords (sentence agent case record))
    out.flush
    return exitOk
  | _ => usage "sentence <agent_ref> --case <path> --record <path>"

def main (args : List String) : IO UInt32 := do
  match args with
  | "sheet" :: rest => cmdSheet rest
  | "install" :: rest => cmdInstall rest
  | "sentence" :: rest => cmdSentence rest
  | [] => usage "sheet | install | sentence"
  | _ => usage "unknown command"

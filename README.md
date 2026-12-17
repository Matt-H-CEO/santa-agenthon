<p align="center">
  <img src="docs/img/hero.png" width="880" alt="Elf on the Shell. A terminal from the recorded run: a leaked token answers 200, Santa signs in 1Password, the token is rotated, and the leaked copy now gets 401 while the app still gets 200.">
</p>

# Elf on the Shell

[![tests](https://github.com/Matt-H-CEO/santa-agenthon/actions/workflows/tests.yml/badge.svg)](https://github.com/Matt-H-CEO/santa-agenthon/actions/workflows/tests.yml)

AI coding agents leave copies of your secrets in chat transcripts, tool logs and shell history, places nobody checks. Elf on the Shell finds those copies, and once you sign off in 1Password, it rotates the key so the leaked copy stops working.

The part I'm proudest of: the only thing that ever leaves your laptop is a short list of counts, and a Lean 4 proof shows that list can't carry more than 207 bits about your machine.

I built it at Santa's Agenthon in San Francisco on 12 December 2026.

**[Watch the 97-second demo](https://youtu.be/EzNCTkfBU28)** · [Try it](#try-it) · [How it works](#how-it-works) · [What's proven](#whats-proven) · [Limits](#limits)

## Try it

```bash
uvx --from git+https://github.com/Matt-H-CEO/santa-agenthon elf-on-the-shell try
```

You don't need any accounts or keys. It builds a throwaway home folder with planted test leaks, scans it, and shows you exactly what would be sent to Grok:

```
EVERYTHING GROK WOULD RECEIVE:
SHEET1 HOLIDAY
LINE 1 TOOL_LOG CANARY WRITE FEW
LINE 2 AGENT_TRANSCRIPT CANARY ECHO MANY
LINE 3 SHELL_HISTORY CANARY ARGUMENT FEW
LINE 4 AGENT_CONFIG CANARY WRITE ONE
LINE 5 DEBUG_FILE CANARY DUMP ONE
END
```

That's the whole payload. There are no paths, no names and no values, only counts in fixed words. On an Apple silicon Mac it runs the proven Gate. Anywhere else it falls back to the Python reference version and says so.

The counts from the live run are on the [public docket page](https://elf-on-the-shell-the-docket-ofrg.pages.grok.bot/).

## Why

When I pointed it at my own laptop, my coding agents had printed secrets into their transcripts at least 74 times. 1Password had already masked 72 of them. The Elf found the other two (both were test values).

Secret scanners look at your repo. This looks at everything around it.

## How it works

<p align="center"><img src="docs/img/how-it-works.png" width="880" alt="Four steps: scan on your laptop, the Gate turns findings into counts, Grok drafts a blocking rule that is tested before install, and you sign in 1Password before the key is rotated."></p>

The Elf knows your secrets only by fingerprint: a keyed one-way hash of each value and its common encodings (raw, JSON, URL, base64). It can find a copy without ever holding the secret.

What leaves your laptop is a short list of counts, for example `SHELL_HISTORY PASSWORD ARGUMENT ONE`. The Gate that writes that list is written in Lean 4, and there's a proof that it can't emit anything else.

Grok reads the list and drafts a rule to block each leak. A rule gets installed only after it blocks the real leak and reworded variants of it inside a no-network sandbox. If Grok's drafts keep missing, a labelled fallback rule is used instead.

Nothing risky happens until you sign with an SSH key held in 1Password, which asks every time. In the recorded run, the agent tried to sign its own pardon, and the request was refused.

## What's proven

`scripts/check-proofs.sh` rebuilds the Gate and checks every theorem. All 13 headline theorems are proven, and all 41 theorems in the sources use only Lean's standard axioms. None of them use `sorry`.

| Theorem | What it guarantees |
|---|---|
| `gate_closed` | Every token on the list is a fixed vocabulary word, a framing word or a line number from 1 to 16 |
| `bits_bound` | One request to Grok carries at most 207 bits that depend on your machine |
| `no_exhibit_no_charge` | No agent is charged without a line showing a copy 1Password hadn't masked |
| `masked_dismissed` | If 1Password masked every copy, the case is dismissed |
| `one_rung` | Each charge moves an agent exactly one step up the punishment ladder |
| `dismissed_never_counts` | A dismissed case never counts against a later one |
| `no_vote` | Grok's answer has no effect on the punishment |
| `install_rule` | A rule is installed exactly when its replay passed |

Some of these are simple on purpose. `no_vote` holds because the judge never reads Grok's answer. The proof is there so that a later change can't quietly break it.

The scanner isn't proven. It's tested, and it can miss a copy.

**Tests.** The suite has 519 tests. On Linux, 375 pass and 144 skip, mostly because they need macOS (`sandbox-exec`, `ssh-keygen` signing, or the Apple silicon Gate binary). CI runs the Linux suite and the proof check on every push.

## Limits

- The full flow is macOS only: `sandbox-exec`, 1Password's SSH agent, and a Gate binary built for Apple silicon. `try` works anywhere with Python 3.12.
- The scanner can miss a copy, for example a secret in an encoding it doesn't expand.
- Rotation only kills a leaked copy where the service reads its key from 1Password, like the demo's North Pole API. For a real provider key, the Elf prints that provider's rotation link instead.
- `try` only finds its own planted canaries, not your real secrets, and it doesn't call Grok.

## The cast

<table><tr>
<td align="center" width="20%"><img src="docs/img/cast-elf.jpg" width="130" alt="The Elf"><br><b>The Elf</b><br><sub>scans, never reads a secret back</sub></td>
<td align="center" width="20%"><img src="docs/img/cast-krampus.jpg" width="130" alt="Krampus"><br><b>Krampus</b><br><sub>Grok: demands punishment, drafts the rules</sub></td>
<td align="center" width="20%"><img src="docs/img/cast-mensch.jpg" width="130" alt="The Mensch on the Bench"><br><b>The Mensch</b><br><sub>decides on evidence alone</sub></td>
<td align="center" width="20%"><img src="docs/img/cast-santa.jpg" width="130" alt="Santa"><br><b>Santa</b><br><sub>you: signs every punishment</sub></td>
<td align="center" width="20%"><img src="docs/img/cast-clerk.jpg" width="130" alt="The Clerk"><br><b>The Clerk</b><br><sub>posts the counts publicly</sub></td>
</tr></table>

Portraits made with xAI's image model. Punishments climb one rung at a time: Coal (block the leak), Birch (rotate the key), then the Shelf and the Sack, which are recorded but not carried out.

## Layout

**The core**

| Folder | What's in it |
|---|---|
| `elf/` | The scanner: where it looks, the one-way fingerprints and the sandbox profiles |
| `gate/` | The Lean Gate and its proofs, plus a Python reference version with the same CLI |
| `vocab/` | The fixed vocabulary every part reads, its conformance tests, and the `op` wrapper that refuses to reveal a secret |
| `mouth/` | The one call to Grok, pinned by hash |
| `bailiff/` | The hook that blocks a leak, rule replay, key rotation and signature checks |
| `elfcli.py` | The `elf` command, one dispatcher for every subcommand |

**The demo**

| Folder | What's in it |
|---|---|
| `court/` | The terminal court, the plain audit report, the public docket and the video kit |
| `steps.py`, `trial` | The demo beats run end to end, and a minimal end-to-end run |
| `scene/` | Where `try` builds its throwaway home folder with planted leaks |
| `stage/` | Placeholders for a web view I didn't build |

**Support**

| Folder | What's in it |
|---|---|
| `config/`, `fixtures/` | Placeholder 1Password Environment IDs and fake secrets for the tests |
| `scripts/`, `Makefile` | The proof check, smoke tests and helpers |
| `tests/` | Cross-cutting tests (each folder also has its own) |
| `docs/VOCAB.md` | The contract between the parts |

## About this repo

I built this at Santa's Agenthon on 12 December 2026, for the "Santa's Security Elf" mission: find exposed credentials and risky permissions. This is a clean copy of my entry. The event code is squashed into one commit (tagged `agenthon-2026`), with my working notes and the demo script removed and the macOS-only tests made to skip cleanly elsewhere. The README, CI and license came after.

Built on 1Password (`op run`, Environments, and the SSH agent for signing) and xAI's Grok API.

MIT License.

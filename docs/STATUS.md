# Work in progress (F0)

Where F0 stands, for whoever picks it up. Delete this file when F0 is merged.

## Branches ready, not merged yet

Stacked in this order, each on top of the one before, starting from `main`:

| Branch | Issue | State |
|---|---|---|
| `fix/23-host-origin` | #23 | done, reviewed |
| `fix/26-atomic-writes` | #26 | done, reviewed |
| `fix/27-config-conflict` | #27 | done, reviewed |
| `fix/24-cancel-run` | #24 | done, reviewed |
| `fix/25-forms-during-run` | #25 | done, reviewed |
| `fix/29-run-ids` | #29 | done, reviewed |
| `feat/90-docker` | #90 | done, reviewed; the browser opening from `cuprum.sh --docker` is not tried by hand |
| `feat/54-energy-balance` | #54 | done, reviewed |
| `feat/100-versions` | #100 | **unfinished**: its last commit is a WIP, untested |

On that stack the suite gives 156 passed, 0 failed; the tests that still need the old external boards are skipped
(`CUPRUM_BOARDS=/nonexistent`).

`feat/22-test-boards` (#22) starts from `main` on its own: the test boards in `tests/boards/` (18 small ones and `Load`)
and `tests/test_boards.py`, 39 passed.

## Left to do, in order

1. #22: move the old tests (folder names Potencia and Control, the comparisons with the old tools) to `Load` and the
   small boards, so nothing is skipped for a missing board; remove those names from `docs/DESIGN.md`; finish
   `tests/boards/README.md`.
2. #22, `Load`: the Kelvin cases do not give the intended values (R41 gives 14 %, R5 should be under 0.5 %), and five of
   six decoupling pins are over 3 mm where only U3.8 should be. Fix the layout or the expected values.
3. Put #22 under the stack, run the complete suite (also in the image), then one PR per issue.
4. #100: finish it or start it again from `feat/54-energy-balance`.
5. #36 CI, then #97: padne for the DC drop and KiTherm for the thermal solve look the closest to run without a window;
   KiCad's demo boards as realistic cases (StickHub is CC BY-NC-SA: use it from the KiCad installation, do not copy it).

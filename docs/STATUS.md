# Work in progress (F0)

Where F0 stands, for whoever picks it up. Delete this file when F0 is closed.

Merged: #23, #24, #25, #26, #27, #29, #54, #90, the generated test boards of #22, and the version number of #100
(CLI, web, results, report and image label).

## Left to do, in order

1. #22: move the old tests (folder names Potencia and Control, the comparisons with the old tools) to `Load` and the
   small boards, so nothing is skipped for a missing board; remove those names from `docs/DESIGN.md`; finish
   `tests/boards/README.md`.
2. #22, `Load`: the Kelvin cases do not give the intended values (R41 gives 14 %, R5 should be under 0.5 %), and five of
   six decoupling pins are over 3 mm where only U3.8 should be. Fix the layout or the expected values.
3. #36: the suite in GitHub Actions with the image of #90; quick tests on every push, slow ones apart.
4. #97: padne for the DC drop and KiTherm for the thermal solve look the closest to run without a window, plus two
   analytic cases for each solver; KiCad's demo boards as realistic cases (StickHub is CC BY-NC-SA: use it from the KiCad
   installation, do not copy it).
5. #100: tests for the version number, `CHANGELOG.md`, the first tag and its release.

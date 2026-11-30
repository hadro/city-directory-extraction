# Working in this repo

## Tests

A script's tests are its own `--self-test`. `python3 tools/mutate.py` runs all of them.

- Never change an expected value, loosen an assert, or delete a check to make a self-test pass.
  If you think the expected value is wrong, stop and show the evidence first: the page image,
  printed line or gold row that proves it wrong. Then say why in the commit message.
- Take new cases from real lines in the corpus (grep the eval files and volumes), not from
  imagination: an invented case only confirms the code you just wrote.
- Before you edit a self-test or the code it covers, run `python3 tools/mutate.py <file>`, and run
  it again after. Each new survivor needs a test case, or a one-line reason it cannot change
  behaviour.

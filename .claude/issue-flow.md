# Issue flow: rules of this repo

The plugin `issue-flow` reads this file. It has only what is special in this repo.

## Read first
Files to read before any change: `AGENTS.md`, then the README section for the part that you change.

## Language
- Repo and GitHub: English
- Texts for users of the product: German and English, in `engine/template/ui.de.json` and `ui.en.json`
- Docs and code comments, only what differs from the default of the plugin (readers, language, style): none

## Checks before each commit
- Commands, in this order, after `git add` (the first one sees only files that git knows):
  1. `git -c core.quotepath=off ls-files | python3 engine/check_tracked.py`
  2. `python3 -m pytest -q`
  3. `python3 engine/build.py example`
  4. `python3 engine/build.py demo`
  5. `python3 engine/print.py demo`. It needs Chrome. Without Chrome, say that this check is missing; `--html-only` does not replace it.
- Then run `git status`: a build adds new ids to `card-ids.json`. Add that file too.
- What every change also needs: README and `AGENTS.md` are still true. Search the diff for private data.

## Checks on GitHub
- Workflows that must be green on a pull request: `demo` (job `test`) and `security` (jobs `gitleaks` and `zizmor`)
- When they do not run: they run on every pull request. The job `deploy` is skipped there; it runs only after a push to `main`.
- `gitleaks` searches the history of all branches. So a finding on another branch turns every new run red. Look at the
  commit of the finding first. Never add a line to `.gitleaksignore` without a yes of the owner.
- Slower tests: none. The browser tests are part of `pytest` and are skipped without Chrome.

## Spec and decisions
- Spec file that changes before the code: none
- Place for decisions of the owner: the pull request, and `AGENTS.md` if the decision is a lasting rule
- Fixed rules that need a yes of the owner before they change: the rules and decisions in `AGENTS.md`, above all
  the frozen storage protocol, a source for every card, and never committing anything from `exams/`. Also permanent card ids
  (README). No yes is needed to keep the file table and the status in `AGENTS.md` true.

## Risk levels

| Level | When | What the owner does |
|---|---|---|
| 🟢 low | docs without rules, content of `example/`, new tests that change no old one | a quick look |
| 🟡 medium | content of `demo/` (it is published), changed or removed tests, engine or page without the topics below, and everything that fits nowhere else | read the named places |
| 🔴 high | workflows, dependencies, saved progress, `storage_key`, changed or removed card ids, `validate.py`, `check_tracked.py`, `.gitignore` and `.gitleaksignore`, tests that guard one of these, which folders get published, messages to other people, and all rules for agents | read these parts line by line |

## Hand test
- Label: `needs-hand-test`
- A pull request needs it when: it changes something that only a real phone, a real voice or the microphone can show

## Independent review
- Label: `review-incomplete`
- A pull request needs it when: a role of the review did not run independently

## Issues
- Label for "waits for something": `blocked`
- Label for "needs a decision, no code": `needs-decision`
- Issues that are reserved for the owner: none

## Test data
Allowed: `example/`, `demo/` and made-up cards. Never content from `exams/`.

## Git
- Platform: GitHub
- Default branch: `main`. A merge publishes the demo on GitHub Pages.
- Push: only after a yes of the owner for that push, see `AGENTS.md`.
- Extra lines in commits and pull requests, for example `Co-Authored-By`: none

## Extra questions for reviewers
- Can a learner lose progress, also with two open tabs or an old page?
- Is the built page unchanged when the new setting is not used?
- Does it work inside claude.ai, on GitHub Pages and as a local file?

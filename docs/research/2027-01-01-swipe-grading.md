# Swipe to grade on the phone

**Question:** Should a flashcard be graded by swiping after a tap has turned it, and which direction means what?
**Date:** 2027-01-01. Built the same day.
**Status of the sources: candidates only.** No page could be opened (network settings), everything below comes from search results.

**Recommendation:** Try it as an extra on touch screens, only on the answer side: right = known, left = wrong. "Partly" stays a
button, because up and down must keep scrolling long answers. The three buttons always stay, and a swipe can be undone.

| Candidate | Principle | Source (search result only) |
|---|---|---|
| Quizlet | tap turns the card; sorts into "Know" and "Still learning"; the directions are not confirmed | <https://help.quizlet.com/hc/en-au/articles/360030988091-Studying-with-Flashcards> |
| AnkiMobile | tap actions set separately for question and answer side; ignores a quick second tap | <https://docs.ankiweb.net/ankimobile/preferences> |
| Anki forum (user reports) | swipes are missed or clash with scrolling; a swipe on the question side should not grade | <https://forums.ankiweb.net/t/swipes-left-right-are-registered-only-half-of-the-time/20381>, <https://forums.ankiweb.net/t/gestures-work-when-they-shouldnt/67535> |
| Flashcards Maker: Swipe Study | right = known, left = review again | <https://apps.apple.com/us/app/-/id6762421994> |
| WCAG 2.2, 2.5.1 and 2.5.7 | every swipe or drag needs an alternative by a single tap | <https://www.w3.org/WAI/WCAG22/Understanding/pointer-gestures>, <https://www.w3.org/WAI/WCAG22/Understanding/dragging-movements> |
| Nielsen Norman Group | hidden swipe actions are hard to find; avoid clashes with page navigation | <https://www.nngroup.com/articles/contextual-swipe/> |

**After the first try on a real iPhone:** the owner finds left = known, right = wrong more natural, so it is built that way, against the
usual direction. Safari cancelled swipes to the right because the moved card made the page wider; touch events fixed it in tests, the next try shows if it holds.

**Look again when** the pages can be opened, before building a fourth direction, or when swipes are missed on a real iPhone.

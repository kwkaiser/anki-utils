---
name: book-cards
description: Generate spaced-repetition flashcards from the part of a book the user has read since the last run, using their KOReader progress from Calibre Web Automated, and add them to Anki. Use when the user asks for flashcards / Anki cards from what they've been reading.
allowed-tools: mcp__books__search_books, mcp__books__get_book, mcp__books__get_progress, mcp__books__read_text, mcp__anki__getTags, mcp__anki__createDeck, mcp__anki__findNotes, mcp__anki__notesInfo, mcp__anki__addNotes, WebSearch
---

# Book cards

Turn the reader's recent reading into flashcards and add them to Anki. The `books` MCP server handles fetching the book and the reader's progress, and the `anki` MCP server handles the collection; your job is choosing the right span of text and writing good cards.

Arguments are optional: a book title or id, and a since override (`position` | `N%` | chapter) if desired.

## 1. Find the book

- If given a numeric id, use it. Otherwise call `search_books` with the title/author.
- If several books match, ask which one. If none was named, ask.

### Book slug, tag and deck

Every book has a slug, used for both its tag and its deck:

- Tag: `book:<slug>` (single colon), e.g. `book:power-broker`, `book:monte-cristo`, `book:gravitys-rainbow`.
- Deck: `active::books::<slug>`, e.g. `active::books::power-broker`.

To find the slug:

- Call `getTags` and look for an existing `book:` tag that matches this book. Reuse its slug if found.
- Otherwise derive one: lowercase kebab-case of the short title, dropping a leading "The"/"A"/"An", punctuation and subtitles (*The Power Broker: Robert Moses and the Fall of New York* → `power-broker`). The tag is created by using it on the new notes. Tell the user you created it.

## 2. Find where the reader is

- Call `get_progress(book_id)`. Its `position` is the **end** of the span (the paragraph they are on), and its `percentage` is recorded on every card.
- Call `get_book(book_id)` for the chapter list, so you can relate positions to chapter titles and sizes.

## 2a. Build a synopsis

Before reading the span, form a short synopsis of the whole book: its subject, central argument or arc, and the people, ideas and themes that matter most. Use it to judge which details in the span are worth a card.

- Start from the `description` returned by `get_book` (the library's blurb, possibly truncated).
- Add what you already know about the book. If it's obscure, or the description is empty, use `WebSearch` for a summary or review.
- Use the synopsis only to choose and frame cards. Never put details from it into cards that the passage itself doesn't cover; the reader hasn't read past their current position.

## 3. Choose the start of the span

Every generated card carries a hidden metadata comment at the end of its Back field (see step 6):

```
<!-- book-cards: book_id=325 position=35:21 read-at=24.05 -->
```

The span starts where the most recent run for this book ended, so the reader never has to pass `since`. In order of preference:

1. A `since` override given in the arguments: a `fragment:block` position, an `N%`, or a chapter name (map it to that chapter's `start` from `get_book`).
2. The last run: `findNotes` with `"deck:active::books::<slug>" tag:ai-generated tag:book:<slug>`, then `notesInfo` on the results. Parse the `book-cards` comment from each Back field and take the `position` from the note with the highest `read-at`. Prefer `position` over `read-at`, since a percentage only maps to an approximate place in the text.
3. Otherwise, the start of the chapter containing the current position. Tell the user you defaulted to this.

If the start equals the current position, there is nothing new: tell the user and stop.

If the span covers more than ~3 chapters, confirm with the user before reading it all.

## 4. Read the span

- Call `read_text(book_id, start, end="progress")`.
- If `next` is set, the text was truncated: keep calling with `start=next` until `next` is null. Write cards for each chunk as you go rather than holding the whole span at once.
- Skip front/back matter (notes, index, bibliography) unless the user asks for it.

## 5. Write the cards

Write cards that help the reader keep what matters a year from now. Let the synopsis guide what that is: favor details that bear on the book's central figures, argument and themes over ones that are merely vivid.

- Prioritize what individual people did, why and with what result, and the general trends the book traces. Also cover key people and their roles, events with their causes and consequences, the author's arguments, and concepts or terms the passage introduces.
- Skip trivia: incidental dates, page numbers, minor names that never recur.
- Don't write cards that are mainly numerical callouts: counts, dollar amounts, acreages, mileages, vote tallies, traffic or attendance figures, dimensions. Test each card by removing its numbers: if no meaningful answer is left, drop the card or ask about the trend or action behind the figures.
  - Skip: "How inadequate were New York City's recreational facilities in 1932?" → 942 teams waiting for 162 baseball diamonds, two outdoor pools.
  - Write: "Why had New York City failed to build the public works its people needed?" → reformers prized economy over construction; Tammany spent the money on patronage and graft.
  - Avoid "how many", "how much" and "by what margin" fronts. A figure may appear in an answer when it makes a trend or action clearer, but the reader shouldn't need to recall it to get the card right.
- One idea per card. The front is a question answerable without the passage.
- Write the front so it still makes sense months later, out of chapter context. Name the specific thing instead of referring back to it: "Smith's 1919 Reconstruction Commission", not "the commission"; "Moses' 1915 civil service rating plan", not "his plan"; "the Bureau of Municipal Research", not "the Bureau". Add the year, place or the person's role when several things in the book could match. Never ask for "an example" with no anchor.
- Keep the back short and easy to scan. When the answer has more than one item (steps, reasons, tactics, consequences), make it a bulleted list with one short item per bullet, not a compound sentence. For example, how Moses took control of the State Council of Parks: vetoed budget requests / wrote bylaws centralizing power / packed the council. Give a two-part question ("what was X, and how did it end?") one labelled bullet per part, such as `What: …` and `Outcome: …`. A single fact stays as one plain sentence.
- Back each card with a short verbatim quote from the passage.
- Aim for roughly one card per 600 words of text, but write fewer when a passage is mostly figures; never use numerical cards to reach the count.
- Don't duplicate cards from earlier runs: compare against the Front fields of the notes found in step 3.

## 6. Add the cards to Anki

Call `createDeck` with `active::books::<slug>` (a no-op if it already exists), then call `addNotes` once with:

- `deckName`: `active::books::<slug>`
- `modelName`: `Basic`
- `tags`: `["ai-generated", "book:<slug>"]`
- `notes`: one per card, with fields:
  - `Front`: the question.
  - `Back`: the answer, then the quote and chapter, then the metadata comment. Every card from one run gets the same comment, built from the `get_progress` call in step 2:

    ```html
    <answer><br><br><blockquote>"<quote>"</blockquote><small><chapter title></small><!-- book-cards: book_id=<book_id> position=<position> read-at=<percentage> -->
    ```

    When the answer is a list, render it as a left-aligned list (the card CSS centers text), optionally with a short lead-in line before it in a `<div>`. The list is already a block, so it needs only one `<br>` before the quote:

    ```html
    <div><lead-in></div><ul style="display:inline-block;text-align:left;margin:0.3em 0"><li><item></li><li><item></li></ul><br><blockquote>"<quote>"</blockquote><small><chapter title></small><!-- book-cards: … -->
    ```

Escape `<`, `>` and `&` in the card text. If any note fails or is skipped as a duplicate, report it.

## 7. Report

Present the cards that were added as a numbered list:

```
1. **Q:** …
   **A:** …
      - … (bulleted items, if the answer is a list)
   > "quote"
```

Then state the book tag and deck (noting if either was newly created), the chapter(s) and span covered as `start` → `end` positions, the `read-at` percentage, and how many notes were created, skipped or failed.

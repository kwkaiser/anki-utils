# anki

Tools for working with a local Anki collection from an agent:

- `addons/`: Anki add-ons, each built as a Nix package
- `packages/books-mcp`: MCP server for books in [Calibre Web Automated](https://github.com/crocodilestick/Calibre-Web-Automated) and KOReader reading progress
- `.mcp.json`: MCP server config for `anki` ([AnkiConnect](https://ankiweb.net/shared/info/2055492159)) and `books`
- `.agents/skills/`: skills for writing cards (`.claude/skills/` symlinks here for Claude Code)

## Dev shell

```sh
nix develop    # or `direnv allow` to use .envrc
cp .env.template .env
```

Fill in `.env` with your Calibre Web Automated URL and credentials. Anki must be running with AnkiConnect installed (default `http://localhost:8765`).

## Add-ons

Every directory in `addons/` is exposed as a flake package:

```sh
nix build .#dynamic-llm
```

To install them declaratively, use the packages with nixpkgs' Anki:

```nix
pkgs.anki.withAddons [
  inputs.anki-utils.packages.${system}.dynamic-llm
  inputs.anki-utils.packages.${system}.leetcode
]
```

- `dynamic-llm`: the `Dynamic LLM` note type, which generates a fresh problem with an LLM on each review. Reads `OPENROUTER_API_KEY` from Anki's environment.
- `leetcode`: the `leetcode` note type, which opens a practice workspace in herdr when a card is reviewed.

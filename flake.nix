{
  description = "Anki MCP server environment and custom add-ons";

  inputs = {
    nixpkgs.url = "github:NixOS/nixpkgs/nixpkgs-unstable";
    flake-utils.url = "github:numtide/flake-utils";
  };

  outputs =
    { nixpkgs, flake-utils, ... }:
    flake-utils.lib.eachDefaultSystem (
      system:
      let
        pkgs = nixpkgs.legacyPackages.${system};
        inherit (nixpkgs) lib;

        addonNames = lib.attrNames (lib.filterAttrs (_: type: type == "directory") (builtins.readDir ./addons));
      in
      {
        packages = lib.genAttrs addonNames (
          name:
          pkgs.anki-utils.buildAnkiAddon {
            pname = name;
            version = "0.1.0";
            src = ./addons/${name};
          }
        );

        devShells.default = pkgs.mkShell {
          packages = [
            pkgs.nodejs_22
            pkgs.curl
            pkgs.jq
            pkgs.python3
            pkgs.uv
          ];

          ANKI_CONNECT_URL = "http://localhost:8765";
          UV_PYTHON = "${pkgs.python3}/bin/python3";
          UV_PYTHON_DOWNLOADS = "never";
        };
      }
    );
}

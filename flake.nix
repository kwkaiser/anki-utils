{
  description = "Anki MCP server environment and custom add-ons";

  inputs.nixpkgs.url = "github:NixOS/nixpkgs/nixpkgs-unstable";

  outputs =
    { self, nixpkgs, ... }:
    let
      lib = nixpkgs.lib;
      eachSystem = lib.genAttrs lib.systems.flakeExposed;
      pkgsFor = system: nixpkgs.legacyPackages.${system};
    in
    {
      packages = eachSystem (
        system:
        let
          pkgs = pkgsFor system;
          addonNames = lib.attrNames (lib.filterAttrs (_: type: type == "directory") (builtins.readDir ./addons));
        in
        lib.genAttrs addonNames (
          name:
          pkgs.anki-utils.buildAnkiAddon {
            pname = name;
            version = "0.1.0";
            src = ./addons/${name};
          }
        )
      );

      devShells = eachSystem (
        system:
        let
          pkgs = pkgsFor system;
        in
        {
          default = pkgs.mkShell {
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
    };
}

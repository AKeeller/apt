# Validate one document per file before using its fields in paths or URLs.
def matches($pattern): type == "string" and test($pattern);
if length != 1 then error("expected one package manifest") else .[0] end
| if (
    keys == ["architectures", "name", "repository", "version"]
    and (.name | matches("^[a-z0-9][a-z0-9+.-]+\\z"))
    and .name == $filename
    # The archive builds this package locally from its public keyring.
    and .name != "akeeller-archive-keyring"
    and (.repository | matches("^[A-Za-z0-9-]+/[A-Za-z0-9_][A-Za-z0-9_.-]*\\z"))
    and (.version | matches("^[0-9]+[.][0-9]+[.][0-9]+\\z"))
    and (.architectures | type == "object" and length > 0
      and (keys - $supported) == []
      and all(.[]; matches("^[0-9a-f]{64}\\z")))
  ) then
    . as $pkg | .architectures | to_entries[]
    | [$pkg.name, $pkg.repository, $pkg.version, .key, .value] | @tsv
  else error("invalid package manifest for " + $filename) end

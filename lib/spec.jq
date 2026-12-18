# Helpers shared by the stages for reading a spec and recorded mappings.

# "/points/{point}" -> regex with one named capture per {segment}
def template_regex:
  "^" + gsub("\\{(?<n>[A-Za-z0-9_]+)\\}"; "(?<\(.n)>[^/?]+)") + "$";

# recorded request -> its path, without the query string
def request_path: (.urlPath // .url // "") | split("?")[0];

# recorded mapping -> the spec endpoint it belongs to, or null
def endpoint_for($spec):
  .request as $r
  | first($spec.endpoints[]
          | (.urlPathTemplate | template_regex) as $regex
          | select(.method == $r.method and ($r | request_path | test($regex))))
    // null;

# "$.a.b" -> ["a","b"]   (plain dotted paths only, no array indexes)
def dotted: ltrimstr("$") | ltrimstr(".") | split(".") | map(select(length > 0));

def json_body: if type == "string" then (try fromjson catch null) else . end;

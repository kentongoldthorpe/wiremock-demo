# "Shell" of a JSON document: its structure and types, with no values.
# The output is plain JSON Schema, so WireMock's matchesJsonSchema accepts it.

# infer: sample document -> schema. Every key seen is marked required and a
# null says nothing about its type, so review the result before trusting it.
def infer:
  if type == "object" then
    {type: "object", properties: with_entries(.value |= infer), required: keys}
  elif type == "array" then
    (map(infer) | unique) as $kinds
    | if ($kinds | length) == 1 then {type: "array", items: $kinds[0]}
      else {type: "array"} end
  elif type == "null" then {}
  else {type: type} end;

def _type_ok($want):
  type as $got
  | . as $v
  | [$want] | flatten
  | any(. == $got or (. == "integer" and $got == "number" and $v == ($v | floor)));

# check: emits one message per mismatch. Understands only type, properties,
# required and items; any other schema keyword is ignored.
def check($schema; $at):
  . as $v
  | (if $schema.type == null or _type_ok($schema.type) then empty
     else "\($at): expected \($schema.type | tostring), got \(type)" end),
    (if type == "object" then
       (($schema.required // [])[] | select(. as $k | $v | has($k) | not)
        | "\($at).\(.): missing"),
       (($schema.properties // {}) | to_entries[]
        | .key as $k | .value as $sub
        | select($v | has($k))
        | $v[$k] | check($sub; "\($at).\($k)"))
     elif type == "array" and $schema.items != null then
       (to_entries[] | .key as $i | .value | check($schema.items; "\($at)[\($i)]"))
     else empty end);

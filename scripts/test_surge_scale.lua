-- Empirically determine whether Surge's raw patch-file param values are
-- REAPER-normalized [0,1] already, or need conversion, by feeding candidate
-- values through TrackFX_FormatParamValue and eyeballing the resulting text.

local ASSIGN_PATH = "/tmp/surge_preset_apply.json"
local OUT_PATH = "/tmp/surge_scale_test_out.txt"

local function read_file(path)
  local f = io.open(path, "r")
  local s = f:read("*a")
  f:close()
  return s
end

-- Minimal JSON array-of-objects parser sufficient for our own generated file.
local function parse_assignments(s)
  local out = {}
  for idx, raw, name in s:gmatch('"index"%s*:%s*(%d+)[^}]-"raw_value"%s*:%s*([%-%d%.eE]+)[^}]-"name"%s*:%s*"([^"]*)"') do
    table.insert(out, {index = tonumber(idx), raw_value = tonumber(raw), name = name})
  end
  return out
end

reaper.Main_OnCommand(40023, 0)
reaper.InsertTrackAtIndex(0, false)
local track = reaper.GetTrack(0, 0)
local fx = reaper.TrackFX_AddByName(track, "Surge XT", false, -1)

local assignments = parse_assignments(read_file(ASSIGN_PATH))

local lines = {}
-- Sample a handful of interesting ones by name.
local sample_names = {
  ["Global Volume"] = true, ["A Osc 1 Type"] = true, ["A Filter 1 Cutoff"] = true,
  ["A Amp EG Attack"] = true, ["A Osc 1 Pitch"] = true, ["M1: -"] = true,
}

for _, a in ipairs(assignments) do
  if sample_names[a.name] then
    local _, cur_val = reaper.TrackFX_GetParam(track, fx, a.index)
    local _, cur_fmt = reaper.TrackFX_GetFormattedParamValue(track, fx, a.index, "")
    local ok, as_raw_fmt = reaper.TrackFX_FormatParamValue(track, fx, a.index, a.raw_value, "")
    table.insert(lines, string.format(
      "%-20s idx=%-4d cur_norm=%.4f cur_fmt=%-15s raw_value=%.4f  format(raw_value)=[ok=%s] %s",
      a.name, a.index, cur_val, cur_fmt, a.raw_value, tostring(ok), as_raw_fmt or "nil"))
  end
end

local f = io.open(OUT_PATH, "w")
f:write(table.concat(lines, "\n") .. "\n")
f:close()

reaper.Main_OnCommand(40004, 0)

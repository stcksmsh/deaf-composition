-- Proof-of-concept: can we load an arbitrary factory .fxp preset file into a
-- headless Surge XT instance via TrackFX_SetPreset(track, fx, filepath)?
-- Runs headless: xvfb-run -a reaper -nosplash scripts/test_preset_load.lua

local OUT_PATH = "/tmp/test_preset_load_out.json"
local PRESET_PATH = "/usr/share/surge-xt/patches_factory/Basses/Bass 5.fxp"

local function json_escape(s)
  return tostring(s):gsub('[\\"]', '\\%0'):gsub("\n", "\\n")
end

local function snapshot_params(track, fx)
  local n = reaper.TrackFX_GetNumParams(track, fx)
  local vals = {}
  for i = 0, math.min(n, 20) - 1 do
    local v = reaper.TrackFX_GetParam(track, fx, i)
    table.insert(vals, v)
  end
  return vals
end

local function write_result(result)
  local f = io.open(OUT_PATH, "w")
  local parts = {}
  for k, v in pairs(result) do
    if type(v) == "string" then
      table.insert(parts, '"' .. k .. '": "' .. json_escape(v) .. '"')
    elseif type(v) == "table" then
      local nums = {}
      for _, x in ipairs(v) do table.insert(nums, tostring(x)) end
      table.insert(parts, '"' .. k .. '": [' .. table.concat(nums, ",") .. ']')
    else
      table.insert(parts, '"' .. k .. '": ' .. tostring(v))
    end
  end
  f:write("{\n  " .. table.concat(parts, ",\n  ") .. "\n}\n")
  f:close()
end

reaper.Main_OnCommand(40023, 0)  -- File: New project
reaper.InsertTrackAtIndex(0, false)
local track = reaper.GetTrack(0, 0)
local fx = reaper.TrackFX_AddByName(track, "Surge XT", false, -1)

local result = {found = fx >= 0}
if fx >= 0 then
  local before_params = snapshot_params(track, fx)
  local _, preset_before = reaper.TrackFX_GetPreset(track, fx, "")

  local set_ok = reaper.TrackFX_SetPreset(track, fx, PRESET_PATH)

  local _, preset_after = reaper.TrackFX_GetPreset(track, fx, "")
  local after_params = snapshot_params(track, fx)

  local changed = 0
  for i = 1, #before_params do
    if math.abs(before_params[i] - (after_params[i] or -999)) > 1e-6 then
      changed = changed + 1
    end
  end

  result.set_ok = set_ok
  result.preset_before = preset_before or ""
  result.preset_after = preset_after or ""
  result.n_params_changed_of_first_20 = changed
  result.before_params = before_params
  result.after_params = after_params
end

write_result(result)
reaper.Main_OnCommand(40004, 0)  -- File: Quit REAPER

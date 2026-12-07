-- reaper_mcp_bridge.lua
-- Native REAPER 7.86+ Lua 5.4 background IPC daemon for Gemini MCP Connector.
-- Zero external dependencies (no Python DLL, no LuaSocket, no C++ extension required).

local Bridge = {}
local ARRAY_MT = { __is_array = true }

local function make_array(t)
  return setmetatable(t or {}, ARRAY_MT)
end

-- ============================================================================
-- Minimal RFC 8259 JSON Encoder / Decoder (Pure Lua 5.4, UTF-8 safe)
-- ============================================================================

local ESCAPE_MAP = {
  ['"']  = '\\"',
  ['\\'] = '\\\\',
  ['\b'] = '\\b',
  ['\f'] = '\\f',
  ['\n'] = '\\n',
  ['\r'] = '\\r',
  ['\t'] = '\\t',
}

local function escape_str(s)
  return s:gsub('[%z\1-\31\\"]', function(c)
    return ESCAPE_MAP[c] or string.format("\\u%04x", string.byte(c))
  end)
end

local function is_array_table(t)
  local mt = getmetatable(t)
  if mt and mt.__is_array then
    return true
  end
  local count = 0
  for k, _ in pairs(t) do
    if type(k) ~= "number" or k < 1 or math.floor(k) ~= k then
      return false
    end
    count = count + 1
  end
  if count == 0 then
    return false
  end
  for i = 1, count do
    if rawget(t, i) == nil then
      return false
    end
  end
  return true
end

function Bridge.json_encode(val)
  local tv = type(val)
  if val == nil then
    return "null"
  elseif tv == "boolean" then
    return val and "true" or "false"
  elseif tv == "number" then
    if val ~= val or val == math.huge or val == -math.huge then
      return "null"
    end
    if math.type and math.type(val) == "integer" then
      return string.format("%d", val)
    end
    return string.format("%.10g", val)
  elseif tv == "string" then
    return '"' .. escape_str(val) .. '"'
  elseif tv == "table" then
    if is_array_table(val) then
      local items = {}
      for i = 1, #val do
        items[i] = Bridge.json_encode(val[i])
      end
      return "[" .. table.concat(items, ",") .. "]"
    else
      local parts = {}
      for k, v in pairs(val) do
        if type(k) == "string" or type(k) == "number" then
          parts[#parts + 1] = '"' .. escape_str(tostring(k)) .. '":' .. Bridge.json_encode(v)
        end
      end
      return "{" .. table.concat(parts, ",") .. "}"
    end
  end
  return "null"
end

function Bridge.json_decode(str)
  local pos = 1
  local len = #str

  local function skip_ws()
    while pos <= len do
      local b = str:byte(pos)
      if b == 32 or b == 9 or b == 10 or b == 13 then
        pos = pos + 1
      else
        break
      end
    end
  end

  local parse_value

  local function parse_string()
    pos = pos + 1 -- skip opening quote
    local buf = {}
    while pos <= len do
      local c = str:sub(pos, pos)
      if c == '"' then
        pos = pos + 1
        return table.concat(buf)
      elseif c == "\\" then
        pos = pos + 1
        local esc = str:sub(pos, pos)
        if esc == '"' or esc == "\\" or esc == "/" then
          buf[#buf + 1] = esc
          pos = pos + 1
        elseif esc == "b" then buf[#buf + 1] = "\b"; pos = pos + 1
        elseif esc == "f" then buf[#buf + 1] = "\f"; pos = pos + 1
        elseif esc == "n" then buf[#buf + 1] = "\n"; pos = pos + 1
        elseif esc == "r" then buf[#buf + 1] = "\r"; pos = pos + 1
        elseif esc == "t" then buf[#buf + 1] = "\t"; pos = pos + 1
        elseif esc == "u" then
          local hex = str:sub(pos + 1, pos + 4)
          local code = tonumber(hex, 16) or 63
          buf[#buf + 1] = utf8 and utf8.char(code) or string.char(code < 128 and code or 63)
          pos = pos + 5
        else
          error("Invalid JSON escape near position " .. tostring(pos))
        end
      else
        buf[#buf + 1] = c
        pos = pos + 1
      end
    end
    error("Unterminated JSON string")
  end

  local function parse_number()
    local start_p = pos
    local sub = str:match("^-?%d+%.?%d*[eE]?[+-]?%d*", pos)
    if not sub or #sub == 0 then
      error("Invalid JSON number at position " .. tostring(start_p))
    end
    pos = pos + #sub
    local n = tonumber(sub)
    if n == nil then
      error("Malformed JSON number: " .. sub)
    end
    return n
  end

  local function parse_array()
    pos = pos + 1
    local arr = make_array({})
    skip_ws()
    if str:sub(pos, pos) == "]" then
      pos = pos + 1
      return arr
    end
    local idx = 1
    while pos <= len do
      skip_ws()
      arr[idx] = parse_value()
      idx = idx + 1
      skip_ws()
      local ch = str:sub(pos, pos)
      if ch == "]" then
        pos = pos + 1
        return arr
      elseif ch == "," then
        pos = pos + 1
      else
        error("Expected ',' or ']' in JSON array at " .. tostring(pos))
      end
    end
    error("Unterminated JSON array")
  end

  local function parse_object()
    pos = pos + 1
    local obj = {}
    skip_ws()
    if str:sub(pos, pos) == "}" then
      pos = pos + 1
      return obj
    end
    while pos <= len do
      skip_ws()
      if str:sub(pos, pos) ~= '"' then
        error("Expected string key in JSON object at " .. tostring(pos))
      end
      local key = parse_string()
      skip_ws()
      if str:sub(pos, pos) ~= ":" then
        error("Expected ':' after key in JSON object at " .. tostring(pos))
      end
      pos = pos + 1
      skip_ws()
      obj[key] = parse_value()
      skip_ws()
      local ch = str:sub(pos, pos)
      if ch == "}" then
        pos = pos + 1
        return obj
      elseif ch == "," then
        pos = pos + 1
      else
        error("Expected ',' or '}' in JSON object at " .. tostring(pos))
      end
    end
    error("Unterminated JSON object")
  end

  parse_value = function()
    skip_ws()
    local ch = str:sub(pos, pos)
    if ch == '"' then
      return parse_string()
    elseif ch == "{" then
      return parse_object()
    elseif ch == "[" then
      return parse_array()
    elseif ch == "t" and str:sub(pos, pos + 3) == "true" then
      pos = pos + 4
      return true
    elseif ch == "f" and str:sub(pos, pos + 4) == "false" then
      pos = pos + 5
      return false
    elseif ch == "n" and str:sub(pos, pos + 3) == "null" then
      pos = pos + 4
      return nil
    elseif ch == "-" or (ch >= "0" and ch <= "9") then
      return parse_number()
    end
    error("Unexpected token at position " .. tostring(pos) .. ": " .. tostring(ch))
  end

  return parse_value()
end

-- ============================================================================
-- Path, File & Unit Helpers
-- ============================================================================

local SEP = package.config:sub(1, 1)

local function join_path(a, b)
  if a:sub(-1) == "/" or a:sub(-1) == "\\" then
    return a .. b
  end
  return a .. SEP .. b
end

local function get_ipc_dir()
  if reaper and reaper.HasExtState("reaper_gemini_mcp", "ipc_dir") then
    local ext = reaper.GetExtState("reaper_gemini_mcp", "ipc_dir")
    if ext and ext ~= "" then
      return ext
    end
  end
  local env_ipc = os.getenv("REAPER_MCP_IPC_DIR")
  if env_ipc and env_ipc ~= "" then
    return env_ipc
  end
  local local_app = os.getenv("LOCALAPPDATA") or os.getenv("HOME") or "."
  return join_path(join_path(local_app, "reaper-gemini-mcp"), "ipc")
end

local function read_file_text(path)
  local f = io.open(path, "rb")
  if not f then
    return nil
  end
  local content = f:read("*a")
  f:close()
  return content
end

local function atomic_write_json(target_path, payload_tbl)
  local tmp_path = target_path .. ".tmp"
  local encoded = Bridge.json_encode(payload_tbl)
  local f, err = io.open(tmp_path, "wb")
  if not f then
    return false, err
  end
  f:write(encoded)
  f:flush()
  f:close()
  os.remove(target_path)
  local ok, ren_err = os.rename(tmp_path, target_path)
  if not ok then
    os.remove(tmp_path)
    return false, ren_err
  end
  return true, nil
end

local function db_to_linear(db)
  if not db or db <= -120.0 then
    return 0.0
  end
  return 10.0 ^ (db / 20.0)
end

local function linear_to_db(amp)
  if not amp or amp <= 1e-6 then
    return -120.0
  end
  return 20.0 * (math.log(amp) / math.log(10.0))
end

local function parse_hex_color(hex)
  if not hex or hex == "" then
    return nil
  end
  local clean = tostring(hex):gsub("^#", "")
  if #clean ~= 6 then
    return nil
  end
  local r = tonumber(clean:sub(1, 2), 16)
  local g = tonumber(clean:sub(3, 4), 16)
  local b = tonumber(clean:sub(5, 6), 16)
  if not (r and g and b) then
    return nil
  end
  return reaper.ColorToNative(r, g, b) | 0x1000000
end

local function parse_display_number(text)
  if not text or text == "" then
    return nil
  end
  local lower = text:lower()
  if lower:find("-inf", 1, true) then
    return -120.0
  end
  if lower:find("+inf", 1, true) or lower:find("inf:1", 1, true) then
    return 1000.0
  end
  local num_str = text:match("[-+]?%d+%.?%d*")
  if not num_str then
    return nil
  end
  local val = tonumber(num_str)
  if not val then
    return nil
  end
  if lower:find("khz", 1, true) then
    val = val * 1000.0
  end
  return val
end

function Bridge.bisect_display(tr, fx, param_idx, target_num, iterations)
  local iters = iterations or 22
  local _, s0 = reaper.TrackFX_FormatParamValueNormalized(tr, fx, param_idx, 0.0, "")
  local _, s1 = reaper.TrackFX_FormatParamValueNormalized(tr, fx, param_idx, 1.0, "")
  local v0 = parse_display_number(s0)
  local v1 = parse_display_number(s1)

  if v0 == nil or v1 == nil then
    error("Parameter " .. tostring(param_idx) .. " has non-numeric formatted display ('" .. tostring(s0) .. "' .. '" .. tostring(s1) .. "'); use normalized or raw instead of target_display.")
  end

  local ascending = (v1 >= v0)
  local lo_v = ascending and v0 or v1
  local hi_v = ascending and v1 or v0

  local best_norm
  if target_num <= lo_v then
    best_norm = ascending and 0.0 or 1.0
  elseif target_num >= hi_v then
    best_norm = ascending and 1.0 or 0.0
  else
    local lo, hi = 0.0, 1.0
    for _ = 1, iters do
      local mid = 0.5 * (lo + hi)
      local _, sm = reaper.TrackFX_FormatParamValueNormalized(tr, fx, param_idx, mid, "")
      local vm = parse_display_number(sm)
      if vm == nil then
        vm = 0.5 * (v0 + v1)
      end
      if ascending then
        if vm < target_num then
          lo = mid
        else
          hi = mid
        end
      else
        if vm > target_num then
          lo = mid
        else
          hi = mid
        end
      end
    end
    best_norm = 0.5 * (lo + hi)
  end

  reaper.TrackFX_SetParamNormalized(tr, fx, param_idx, best_norm)
  local _, disp = reaper.TrackFX_GetFormattedParamValue(tr, fx, param_idx, "")
  return disp
end

-- ============================================================================
-- Track & FX Resolution Helpers
-- ============================================================================

local function get_track_name(tr)
  if tr == reaper.GetMasterTrack(0) then
    return "Master"
  end
  local _, nm = reaper.GetSetMediaTrackInfo_String(tr, "P_NAME", "", false)
  return nm or ""
end

local function resolve_track(ref)
  if ref == nil then
    error("Track reference is required")
  end
  if type(ref) == "string" and ref:lower() == "master" then
    return reaper.GetMasterTrack(0), 0, "Master"
  end
  local count = reaper.CountTracks(0)
  if type(ref) == "number" or (type(ref) == "string" and ref:match("^%d+$")) then
    local idx1 = tonumber(ref)
    if idx1 and idx1 >= 1 and idx1 <= count then
      local tr = reaper.GetTrack(0, idx1 - 1)
      return tr, idx1, get_track_name(tr)
    end
    error("Track index out of range: " .. tostring(ref) .. " (project has " .. tostring(count) .. " tracks)")
  end

  local target = tostring(ref)
  local target_lower = target:lower()
  -- Exact GUID or exact name match first, then case-insensitive match
  for i = 0, count - 1 do
    local tr = reaper.GetTrack(0, i)
    local guid = reaper.GetTrackGUID(tr)
    local nm = get_track_name(tr)
    if guid == target or nm == target then
      return tr, i + 1, nm
    end
  end
  for i = 0, count - 1 do
    local tr = reaper.GetTrack(0, i)
    local nm = get_track_name(tr)
    if nm:lower() == target_lower then
      return tr, i + 1, nm
    end
  end
  error("Track not found: '" .. target .. "'")
end

local function find_or_add_fx(tr, fx_name, fx_index_opt)
  local cnt = reaper.TrackFX_GetCount(tr)
  local needle = fx_name:lower()
  if fx_index_opt ~= nil then
    local idx = math.floor(tonumber(fx_index_opt))
    if idx < 0 or idx >= cnt then
      error("fx_index " .. tostring(idx) .. " out of range (track has " .. tostring(cnt) .. " FX)")
    end
    local _, cur_nm = reaper.TrackFX_GetFXName(tr, idx, "")
    if not cur_nm or not cur_nm:lower():find(needle, 1, true) then
      error("fx_index " .. tostring(idx) .. " contains '" .. tostring(cur_nm) .. "', expected '" .. fx_name .. "'")
    end
    return idx, false
  end
  for i = 0, cnt - 1 do
    local _, nm = reaper.TrackFX_GetFXName(tr, i, "")
    if nm and nm:lower():find(needle, 1, true) then
      return i, false
    end
  end
  local added = reaper.TrackFX_AddByName(tr, fx_name, false, -1)
  if added < 0 then
    error("Failed to instantiate native FX '" .. fx_name .. "'")
  end
  return added, true
end

local function find_param_index(tr, fx, name_or_idx)
  if type(name_or_idx) == "number" then
    return math.floor(name_or_idx)
  end
  local as_num = tonumber(name_or_idx)
  if as_num ~= nil and tostring(name_or_idx):match("^%d+$") then
    return math.floor(as_num)
  end
  local needle = tostring(name_or_idx):lower()
  local pcount = reaper.TrackFX_GetNumParams(tr, fx)
  for p = 0, pcount - 1 do
    local _, pnm = reaper.TrackFX_GetParamName(tr, fx, p, "")
    if pnm and pnm:lower() == needle then
      return p
    end
  end
  for p = 0, pcount - 1 do
    local _, pnm = reaper.TrackFX_GetParamName(tr, fx, p, "")
    if pnm and pnm:lower():find(needle, 1, true) then
      return p
    end
  end
  error("FX parameter not found: '" .. tostring(name_or_idx) .. "'")
end

local function dump_fx_summary(tr, fx, include_all_params)
  local _, nm = reaper.TrackFX_GetFXName(tr, fx, "")
  local enabled = reaper.TrackFX_GetEnabled(tr, fx)
  local out = {
    fx_index = fx,
    name = nm or "",
    enabled = enabled,
  }
  if include_all_params then
    local params = make_array({})
    local pcount = reaper.TrackFX_GetNumParams(tr, fx)
    for p = 0, pcount - 1 do
      local _, pnm = reaper.TrackFX_GetParamName(tr, fx, p, "")
      local _, disp = reaper.TrackFX_GetFormattedParamValue(tr, fx, p, "")
      local norm = reaper.TrackFX_GetParamNormalized(tr, fx, p)
      params[#params + 1] = {
        index = p,
        name = pnm or "",
        display = disp or "",
        normalized = norm,
      }
    end
    out.params = params
  end
  return out
end

local function with_undo(label, fn)
  reaper.Undo_BeginBlock2(0)
  reaper.PreventUIRefresh(1)
  local ok, result = xpcall(fn, function(e) return tostring(e) end)
  reaper.PreventUIRefresh(-1)
  reaper.TrackList_AdjustWindows(false)
  reaper.UpdateArrange()
  reaper.Undo_EndBlock2(0, label, -1)
  if not ok then
    error(result, 0)
  end
  return result
end

local function serialize_track_info(tr, idx1, include_items, include_fx)
  local nm = get_track_name(tr)
  local vol = reaper.GetMediaTrackInfo_Value(tr, "D_VOL")
  local pan = reaper.GetMediaTrackInfo_Value(tr, "D_PAN")
  local width = reaper.GetMediaTrackInfo_Value(tr, "D_WIDTH")
  local mute = reaper.GetMediaTrackInfo_Value(tr, "B_MUTE") ~= 0
  local solo = reaper.GetMediaTrackInfo_Value(tr, "I_SOLO") ~= 0
  local phase = reaper.GetMediaTrackInfo_Value(tr, "B_PHASE") ~= 0
  local folder_depth = math.floor(reaper.GetMediaTrackInfo_Value(tr, "I_FOLDERDEPTH"))
  local nchan = math.floor(reaper.GetMediaTrackInfo_Value(tr, "I_NCHAN"))

  local sends = make_array({})
  local send_cnt = reaper.GetTrackNumSends(tr, 0)
  for s = 0, send_cnt - 1 do
    local dest_tr = reaper.GetTrackSendInfo_Value(tr, 0, s, "P_DESTTRACK")
    local dest_nm = dest_tr and get_track_name(dest_tr) or ""
    local svol = reaper.GetTrackSendInfo_Value(tr, 0, s, "D_VOL")
    local dst_chan = math.floor(reaper.GetTrackSendInfo_Value(tr, 0, s, "I_DSTCHAN"))
    sends[#sends + 1] = {
      send_index = s,
      dest_track_name = dest_nm,
      volume_db = linear_to_db(svol),
      dest_channel = dst_chan,
      is_sidechain_3_4 = (dst_chan == 2),
    }
  end

  local info = {
    index = idx1,
    guid = reaper.GetTrackGUID(tr),
    name = nm,
    volume_db = linear_to_db(vol),
    pan = pan,
    width = width,
    mute = mute,
    solo = solo,
    phase_invert = phase,
    num_channels = nchan,
    is_folder = (folder_depth == 1),
    folder_depth = folder_depth,
    sends = sends,
  }

  if include_fx then
    local fx_list = make_array({})
    local fxc = reaper.TrackFX_GetCount(tr)
    for f = 0, fxc - 1 do
      fx_list[#fx_list + 1] = dump_fx_summary(tr, f, false)
    end
    info.fx_chain = fx_list
  end

  if include_items then
    local items = make_array({})
    local icnt = reaper.CountTrackMediaItems(tr)
    for it = 0, icnt - 1 do
      local item = reaper.GetTrackMediaItem(tr, it)
      local pos = reaper.GetMediaItemInfo_Value(item, "D_POSITION")
      local length = reaper.GetMediaItemInfo_Value(item, "D_LENGTH")
      local take = reaper.GetActiveTake(item)
      local take_nm = ""
      local src_file = ""
      local is_midi = false
      if take then
        take_nm = reaper.GetTakeName(take) or ""
        is_midi = reaper.TakeIsMIDI(take)
        local src = reaper.GetMediaItemTake_Source(take)
        if src then
          src_file = reaper.GetMediaSourceFileName(src, "") or ""
        end
      end
      items[#items + 1] = {
        position_sec = pos,
        length_sec = length,
        take_name = take_nm,
        source_file = src_file,
        is_midi = is_midi,
      }
    end
    info.items = items
  end

  return info
end

-- ============================================================================
-- Non-Destructive Render Engine (32-bit float WAV for pre/post-FX DSP & Mix)
-- ============================================================================

-- Base64("evaw" + \x20\x00\x01) = 32-bit float WAV; Base64("evaw" + \x18\x00\x01) = 24-bit PCM WAV
local WAV_32F_B64 = "ZXZhdyAAAQ=="
local WAV_24P_B64 = "ZXZhdxgAAQ=="
local ACTION_RENDER_AUTOCLOSE = 42230

local RENDER_STR_KEYS = { "RENDER_FILE", "RENDER_PATTERN", "RENDER_FORMAT", "RENDER_FORMAT2" }
local RENDER_NUM_KEYS = {
  "RENDER_SETTINGS",
  "RENDER_BOUNDSFLAG",
  "RENDER_STARTPOS",
  "RENDER_ENDPOS",
  "RENDER_SRATE",
  "RENDER_CHANNELS",
  "RENDER_ADDTOPROJ",
  "RENDER_TAILFLAG",
  "RENDER_TAILMS",
  "RENDER_DITHER",
  "RENDER_NORMALIZE",
  "RENDER_NORMALIZE_TARGET",
}

local function snapshot_render_settings()
  local snap = { strings = {}, numbers = {}, tracks = {} }
  for _, k in ipairs(RENDER_STR_KEYS) do
    local _, v = reaper.GetSetProjectInfo_String(0, k, "", false)
    snap.strings[k] = v or ""
  end
  for _, k in ipairs(RENDER_NUM_KEYS) do
    snap.numbers[k] = reaper.GetSetProjectInfo(0, k, 0, false)
  end
  local ts_start, ts_end = reaper.GetSet_LoopTimeRange2(0, false, false, 0, 0, false)
  snap.ts_start = ts_start
  snap.ts_end = ts_end

  local cnt = reaper.CountTracks(0)
  for i = 0, cnt - 1 do
    local tr = reaper.GetTrack(0, i)
    snap.tracks[i] = {
      tr = tr,
      selected = reaper.IsTrackSelected(tr),
      solo = reaper.GetMediaTrackInfo_Value(tr, "I_SOLO"),
      fxen = reaper.GetMediaTrackInfo_Value(tr, "I_FXEN"),
    }
  end
  snap.master_fxen = reaper.GetMediaTrackInfo_Value(reaper.GetMasterTrack(0), "I_FXEN")
  return snap
end

local function restore_render_settings(snap)
  for k, v in pairs(snap.strings) do
    reaper.GetSetProjectInfo_String(0, k, v, true)
  end
  for k, v in pairs(snap.numbers) do
    reaper.GetSetProjectInfo(0, k, v, true)
  end
  reaper.GetSet_LoopTimeRange2(0, true, false, snap.ts_start, snap.ts_end, false)
  for _, st in pairs(snap.tracks) do
    if reaper.ValidatePtr2(0, st.tr, "MediaTrack*") then
      reaper.SetTrackSelected(st.tr, st.selected)
      reaper.SetMediaTrackInfo_Value(st.tr, "I_SOLO", st.solo)
      reaper.SetMediaTrackInfo_Value(st.tr, "I_FXEN", st.fxen)
    end
  end
  reaper.SetMediaTrackInfo_Value(reaper.GetMasterTrack(0), "I_FXEN", snap.master_fxen)
end

local function split_dir_and_stem(full_path)
  local norm = full_path:gsub("/", SEP):gsub("\\", SEP)
  local dir, leaf = norm:match("^(.*)" .. SEP .. "([^" .. SEP .. "]+)$")
  if not dir then
    dir = "."
    leaf = norm
  end
  local stem = leaf:gsub("%.[wW][aA][vV]$", "")
  return dir, stem
end

local function execute_render_guarded(opts)
  local proj_len = reaper.GetProjectLength(0)
  if proj_len <= 0.001 then
    error("Project is empty (length is 0s); add or record audio before rendering/analyzing.")
  end

  local snap = snapshot_render_settings()
  local ok, res_or_err = xpcall(function()
    local out_dir, out_stem = split_dir_and_stem(opts.output_path)
    reaper.RecursiveCreateDirectory(out_dir, 0)
    os.remove(opts.output_path)

    reaper.GetSetProjectInfo_String(0, "RENDER_FILE", out_dir, true)
    reaper.GetSetProjectInfo_String(0, "RENDER_PATTERN", out_stem, true)
    reaper.GetSetProjectInfo_String(0, "RENDER_FORMAT", opts.format_b64 or WAV_32F_B64, true)
    reaper.GetSetProjectInfo_String(0, "RENDER_FORMAT2", "", true)
    reaper.GetSetProjectInfo(0, "RENDER_SETTINGS", opts.render_settings or 0, true)
    reaper.GetSetProjectInfo(0, "RENDER_CHANNELS", 2, true)
    reaper.GetSetProjectInfo(0, "RENDER_ADDTOPROJ", 0, true)
    reaper.GetSetProjectInfo(0, "RENDER_TAILFLAG", 0, true)
    reaper.GetSetProjectInfo(0, "RENDER_DITHER", 0, true)
    reaper.GetSetProjectInfo(0, "RENDER_SRATE", (opts.sample_rate and opts.sample_rate > 0) and opts.sample_rate or 0, true)

    if opts.normalize_lufs ~= nil then
      reaper.GetSetProjectInfo(0, "RENDER_NORMALIZE", 1, true)
      reaper.GetSetProjectInfo(0, "RENDER_NORMALIZE_TARGET", db_to_linear(tonumber(opts.normalize_lufs)), true)
    else
      reaper.GetSetProjectInfo(0, "RENDER_NORMALIZE", 0, true)
    end

    -- Clear active solos across all tracks during isolated stem or master renders (restored via snap)
    local t_cnt = reaper.CountTracks(0)
    for ti = 0, t_cnt - 1 do
      local t_obj = reaper.GetTrack(0, ti)
      reaper.SetMediaTrackInfo_Value(t_obj, "I_SOLO", 0)
    end

    if opts.start_sec ~= nil or opts.end_sec ~= nil then
      local s_pos = tonumber(opts.start_sec)
      local e_pos = tonumber(opts.end_sec)
      if not s_pos or not e_pos or e_pos <= s_pos or s_pos < 0 then
        error("Invalid custom render range: require 0 <= start_sec < end_sec")
      end
      reaper.GetSetProjectInfo(0, "RENDER_BOUNDSFLAG", 0, true)
      reaper.GetSetProjectInfo(0, "RENDER_STARTPOS", s_pos, true)
      reaper.GetSetProjectInfo(0, "RENDER_ENDPOS", e_pos, true)
    elseif opts.bounds == "time_selection" then
      if snap.ts_end <= snap.ts_start then
        error("bounds='time_selection' requested, but project has no active time selection")
      end
      reaper.GetSetProjectInfo(0, "RENDER_BOUNDSFLAG", 2, true)
    else
      reaper.GetSetProjectInfo(0, "RENDER_BOUNDSFLAG", 1, true)
    end

    if opts.setup_tracks then
      opts.setup_tracks()
    end

    local _, targets_raw = reaper.GetSetProjectInfo_String(0, "RENDER_TARGETS", "", false)
    local first_target = (targets_raw or ""):match("^([^;]+)")
    if first_target and first_target ~= "" and first_target ~= opts.output_path then
      os.remove(first_target)
    end

    reaper.Main_OnCommand(ACTION_RENDER_AUTOCLOSE, 0)

    local f_check = io.open(opts.output_path, "rb")
    if f_check then
      f_check:close()
    elseif first_target and first_target ~= "" then
      local f_alt = io.open(first_target, "rb")
      if f_alt then
        f_alt:close()
        os.remove(opts.output_path)
        os.rename(first_target, opts.output_path)
      end
    end

    local f_final = io.open(opts.output_path, "rb")
    if not f_final then
      error("REAPER render did not produce expected output file: " .. tostring(opts.output_path))
    end
    local sz = f_final:seek("end") or 0
    f_final:close()
    return { output_path = opts.output_path, size_bytes = sz }
  end, function(e) return tostring(e) end)

  restore_render_settings(snap)
  if not ok then
    error(res_or_err, 0)
  end
  return res_or_err
end

-- ============================================================================
-- IPC Operation Handlers (25 ops matching server.py)
-- ============================================================================

local HANDLERS = {}

function HANDLERS.get_project_state(params)
  local inc_items = params.include_items ~= false
  local inc_fx = params.include_fx ~= false
  local _, proj_name = reaper.GetSetProjectInfo_String(0, "PROJECT_NAME", "", false)
  local proj_path = reaper.GetProjectPath("")
  local tempo = reaper.Master_GetTempo()
  local _, num, denom = reaper.TimeMap_GetTimeSigAtTime(0, 0)
  local srate = reaper.GetSetProjectInfo(0, "PROJECT_SRATE", 0, false)
  local ts_start, ts_end = reaper.GetSet_LoopTimeRange2(0, false, false, 0, 0, false)

  local tracks = make_array({})
  local count = reaper.CountTracks(0)
  for i = 0, count - 1 do
    local tr = reaper.GetTrack(0, i)
    tracks[#tracks + 1] = serialize_track_info(tr, i + 1, inc_items, inc_fx)
  end

  local master_info = serialize_track_info(reaper.GetMasterTrack(0), 0, false, inc_fx)

  return {
    project_name = proj_name or "",
    project_path = proj_path or "",
    tempo_bpm = tempo,
    time_signature = string.format("%d/%d", math.floor(num or 4), math.floor(denom or 4)),
    sample_rate = srate,
    length_sec = reaper.GetProjectLength(0),
    cursor_sec = reaper.GetCursorPosition(),
    time_selection = { start_sec = ts_start, end_sec = ts_end },
    track_count = count,
    master = master_info,
    tracks = tracks,
  }
end

function HANDLERS.manage_project(params)
  local act = params.action
  if act == "new" then
    reaper.Main_OnCommand(40023, 0) -- File: New project
    return { action = "new" }
  elseif act == "open" then
    if not params.path or params.path == "" then
      error("path is required to open a project")
    end
    if reaper.IsProjectDirty(0) ~= 0 and not params.discard_unsaved then
      error("Current project has unsaved changes; call manage_project(action='save') first before opening another project.")
    end
    local open_target = params.discard_unsaved and ("noprompt:" .. params.path) or params.path
    reaper.Main_openProject(open_target)
    return { action = "open", path = params.path }
  elseif act == "save" then
    if params.path and params.path ~= "" then
      reaper.Main_SaveProjectEx(0, params.path, 8)
    else
      reaper.Main_SaveProject(0, false)
    end
    return { action = "save", path = params.path }
  elseif act == "set_tempo_timesig" then
    return with_undo("Set tempo / time signature", function()
      if params.tempo_bpm then
        reaper.SetCurrentBPM(0, tonumber(params.tempo_bpm), true)
      end
      if params.time_sig_num and params.time_sig_den then
        local bpm = params.tempo_bpm and tonumber(params.tempo_bpm) or reaper.Master_GetTempo()
        reaper.SetTempoTimeSigMarker(
          0, -1, 0.0, -1, -1, bpm,
          math.floor(tonumber(params.time_sig_num)),
          math.floor(tonumber(params.time_sig_den)),
          false
        )
      end
      return {
        tempo_bpm = reaper.Master_GetTempo(),
      }
    end)
  end
  error("Unknown manage_project action: " .. tostring(act))
end

function HANDLERS.transport_control(params)
  local act = params.action
  if act == "play" then
    reaper.OnPlayButton()
  elseif act == "stop" then
    reaper.OnStopButton()
  elseif act == "pause" then
    reaper.OnPauseButton()
  elseif act == "set_cursor" then
    reaper.SetEditCurPos(tonumber(params.position_sec) or 0.0, true, false)
  elseif act == "set_time_selection" then
    local s = tonumber(params.time_sel_start) or 0.0
    local e = tonumber(params.time_sel_end) or 0.0
    reaper.GetSet_LoopTimeRange2(0, true, false, s, e, false)
  end
  return {
    action = act,
    cursor_sec = reaper.GetCursorPosition(),
    play_state = reaper.GetPlayState(),
  }
end

function HANDLERS.undo_redo(params)
  if params.action == "redo" then
    local ok = reaper.Undo_DoRedo2(0)
    return { action = "redo", performed = (ok ~= 0), can_redo_next = reaper.Undo_CanRedo2(0) or "" }
  else
    local label = reaper.Undo_CanUndo2(0) or ""
    local ok = reaper.Undo_DoUndo2(0)
    return { action = "undo", undone_label = label, performed = (ok ~= 0) }
  end
end

function HANDLERS.mix_snapshot(params)
  local act = params.action
  local snap_name = tostring(params.name or "Snapshot A")
  local section = "reaper_gemini_snapshots"
  local _, index_raw = reaper.GetProjExtState(0, section, "_index")
  local names_tbl = (index_raw and index_raw ~= "") and Bridge.json_decode(index_raw) or {}

  if act == "list" then
    local arr = make_array({})
    for k, v in pairs(names_tbl) do
      if v then arr[#arr + 1] = k end
    end
    table.sort(arr)
    return { action = "list", snapshots = arr }
  elseif act == "delete" then
    reaper.SetProjExtState(0, section, "snap_" .. snap_name, "")
    names_tbl[snap_name] = nil
    reaper.SetProjExtState(0, section, "_index", Bridge.json_encode(names_tbl))
    return { action = "delete", deleted = snap_name }
  elseif act == "save" then
    local function capture_track_state(tr)
      local fx_snap = make_array({})
      local fxc = reaper.TrackFX_GetCount(tr)
      for f = 0, fxc - 1 do
        local pvals = make_array({})
        local pc = reaper.TrackFX_GetNumParams(tr, f)
        for p = 0, pc - 1 do
          pvals[p + 1] = reaper.TrackFX_GetParam(tr, f, p)
        end
        local eq_bands = {}
        for slot = 0, 23 do
          local ok_bt, bt_str = reaper.TrackFX_GetNamedConfigParm(tr, f, "BANDTYPE" .. tostring(slot))
          local ok_be, be_str = reaper.TrackFX_GetNamedConfigParm(tr, f, "BANDENABLED" .. tostring(slot))
          if not ok_bt then break end
          eq_bands[tostring(slot)] = { bt = bt_str, en = ok_be and be_str or "1" }
        end
        fx_snap[f + 1] = {
          fx_guid = reaper.TrackFX_GetFXGUID(tr, f) or "",
          enabled = reaper.TrackFX_GetEnabled(tr, f),
          params = pvals,
          eq_bands = eq_bands,
        }
      end
      return {
        vol = reaper.GetMediaTrackInfo_Value(tr, "D_VOL"),
        pan = reaper.GetMediaTrackInfo_Value(tr, "D_PAN"),
        width = reaper.GetMediaTrackInfo_Value(tr, "D_WIDTH"),
        mute = reaper.GetMediaTrackInfo_Value(tr, "B_MUTE"),
        solo = reaper.GetMediaTrackInfo_Value(tr, "I_SOLO"),
        phase = reaper.GetMediaTrackInfo_Value(tr, "B_PHASE"),
        fx = fx_snap,
      }
    end

    local state = { tracks = {}, master = capture_track_state(reaper.GetMasterTrack(0)) }
    local cnt = reaper.CountTracks(0)
    for i = 0, cnt - 1 do
      local tr = reaper.GetTrack(0, i)
      state.tracks[reaper.GetTrackGUID(tr)] = capture_track_state(tr)
    end
    reaper.SetProjExtState(0, section, "snap_" .. snap_name, Bridge.json_encode(state))
    names_tbl[snap_name] = true
    reaper.SetProjExtState(0, section, "_index", Bridge.json_encode(names_tbl))
    local arr = make_array({})
    for k, v in pairs(names_tbl) do
      if v then arr[#arr + 1] = k end
    end
    table.sort(arr)
    return { action = "save", saved = snap_name, snapshots = arr }
  elseif act == "load" then
    local _, raw = reaper.GetProjExtState(0, section, "snap_" .. snap_name)
    if not raw or raw == "" then
      error("Snapshot not found: '" .. snap_name .. "'")
    end
    local state = Bridge.json_decode(raw)
    return with_undo("Restore Mix Snapshot: " .. snap_name, function()
      local function apply_track_state(tr, ts, is_master)
        reaper.SetMediaTrackInfo_Value(tr, "D_VOL", ts.vol)
        reaper.SetMediaTrackInfo_Value(tr, "D_PAN", ts.pan)
        if not is_master then
          reaper.SetMediaTrackInfo_Value(tr, "D_WIDTH", ts.width)
          reaper.SetMediaTrackInfo_Value(tr, "B_MUTE", ts.mute)
          reaper.SetMediaTrackInfo_Value(tr, "I_SOLO", ts.solo)
          reaper.SetMediaTrackInfo_Value(tr, "B_PHASE", ts.phase)
        end
        if ts.fx then
          local by_guid = {}
          for idx_s = 1, #ts.fx do
            local entry = ts.fx[idx_s]
            if entry and entry.fx_guid and entry.fx_guid ~= "" then
              by_guid[entry.fx_guid] = entry
            end
          end
          local fxc = reaper.TrackFX_GetCount(tr)
          for f = 0, fxc - 1 do
            local cur_guid = reaper.TrackFX_GetFXGUID(tr, f) or ""
            local fs = by_guid[cur_guid]
            if fs then
              reaper.TrackFX_SetEnabled(tr, f, fs.enabled and true or false)
              if fs.eq_bands then
                for slot_k, eb in pairs(fs.eq_bands) do
                  reaper.TrackFX_SetNamedConfigParm(tr, f, "BANDTYPE" .. slot_k, tostring(eb.bt))
                  reaper.TrackFX_SetNamedConfigParm(tr, f, "BANDENABLED" .. slot_k, tostring(eb.en))
                end
              end
              if fs.params then
                local cur_pc = reaper.TrackFX_GetNumParams(tr, f)
                for p = 1, math.min(#fs.params, cur_pc) do
                  reaper.TrackFX_SetParam(tr, f, p - 1, fs.params[p])
                end
              end
            else
              -- FX was added after the snapshot was saved: bypass it cleanly for true A/B
              reaper.TrackFX_SetEnabled(tr, f, false)
            end
          end
        end
      end

      local restored = 0
      if state.master then
        apply_track_state(reaper.GetMasterTrack(0), state.master, true)
      end
      local cnt = reaper.CountTracks(0)
      for i = 0, cnt - 1 do
        local tr = reaper.GetTrack(0, i)
        local guid = reaper.GetTrackGUID(tr)
        local ts = state.tracks and state.tracks[guid]
        if ts then
          restored = restored + 1
          apply_track_state(tr, ts, false)
        end
      end
      return { action = "load", loaded = snap_name, tracks_restored = restored }
    end)
  end
  error("Invalid mix_snapshot action: " .. tostring(act))
end

function HANDLERS.create_track(params)
  return with_undo("Create Track: " .. tostring(params.name), function()
    local cnt = reaper.CountTracks(0)
    local insert_idx = cnt
    if params.index ~= nil then
      insert_idx = math.max(0, math.min(cnt, math.floor(tonumber(params.index)) - 1))
    end
    reaper.InsertTrackAtIndex(insert_idx, true)
    local tr = reaper.GetTrack(0, insert_idx)
    if params.name then
      reaper.GetSetMediaTrackInfo_String(tr, "P_NAME", tostring(params.name), true)
    end
    local col = parse_hex_color(params.color_hex)
    if col then
      reaper.SetMediaTrackInfo_Value(tr, "I_CUSTOMCOLOR", col)
    end
    if params.folder_parent_track ~= nil then
      local parent_tr, parent_idx1 = resolve_track(params.folder_parent_track)
      if parent_tr == reaper.GetMasterTrack(0) then
        error("Master track cannot be used as folder_parent_track")
      end
      reaper.SetOnlyTrackSelected(tr)
      reaper.ReorderSelectedTracks(parent_idx1, 1)
    end
    local _, final_idx1 = resolve_track(reaper.GetTrackGUID(tr))
    return serialize_track_info(tr, final_idx1, false, false)
  end)
end

function HANDLERS.create_tracks_batch(params)
  return with_undo("Create Tracks Batch", function()
    local created = make_array({})
    local function insert_spec(spec)
      local idx0 = reaper.CountTracks(0)
      reaper.InsertTrackAtIndex(idx0, true)
      local tr = reaper.GetTrack(0, idx0)
      reaper.GetSetMediaTrackInfo_String(tr, "P_NAME", tostring(spec.name or "Track"), true)
      local col = parse_hex_color(spec.color_hex)
      if col then
        reaper.SetMediaTrackInfo_Value(tr, "I_CUSTOMCOLOR", col)
      end
      created[#created + 1] = { index = idx0 + 1, name = tostring(spec.name or "Track") }
      local last_leaf = tr
      if spec.children and #spec.children > 0 then
        reaper.SetMediaTrackInfo_Value(tr, "I_FOLDERDEPTH", 1)
        for c = 1, #spec.children do
          last_leaf = insert_spec(spec.children[c])
        end
        local cur_d = reaper.GetMediaTrackInfo_Value(last_leaf, "I_FOLDERDEPTH")
        reaper.SetMediaTrackInfo_Value(last_leaf, "I_FOLDERDEPTH", cur_d - 1)
      elseif spec.is_folder then
        reaper.SetMediaTrackInfo_Value(tr, "I_FOLDERDEPTH", 1)
      end
      return last_leaf
    end
    for i = 1, #params.tracks do
      insert_spec(params.tracks[i])
    end
    return { created = created }
  end)
end

function HANDLERS.set_track_mixer(params)
  return with_undo("Update Track Mixer", function()
    local tr, idx1 = resolve_track(params.track)
    if params.name ~= nil and tr ~= reaper.GetMasterTrack(0) then
      reaper.GetSetMediaTrackInfo_String(tr, "P_NAME", tostring(params.name), true)
    end
    if params.volume_db ~= nil then
      reaper.SetMediaTrackInfo_Value(tr, "D_VOL", db_to_linear(tonumber(params.volume_db)))
    end
    if params.pan ~= nil then
      reaper.SetMediaTrackInfo_Value(tr, "D_PAN", math.max(-1.0, math.min(1.0, tonumber(params.pan))))
    end
    if params.width ~= nil then
      reaper.SetMediaTrackInfo_Value(tr, "D_WIDTH", math.max(-1.0, math.min(1.0, tonumber(params.width))))
    end
    if params.mute ~= nil then
      reaper.SetMediaTrackInfo_Value(tr, "B_MUTE", params.mute and 1 or 0)
    end
    if params.solo ~= nil then
      reaper.SetMediaTrackInfo_Value(tr, "I_SOLO", params.solo and 2 or 0)
    end
    if params.phase_invert ~= nil then
      reaper.SetMediaTrackInfo_Value(tr, "B_PHASE", params.phase_invert and 1 or 0)
    end
    local col = parse_hex_color(params.color_hex)
    if col then
      reaper.SetMediaTrackInfo_Value(tr, "I_CUSTOMCOLOR", col)
    end
    return serialize_track_info(tr, idx1, false, false)
  end)
end

function HANDLERS.delete_track(params)
  return with_undo("Delete Track", function()
    local tr, idx1, nm = resolve_track(params.track)
    if tr == reaper.GetMasterTrack(0) then
      error("Cannot delete Master track")
    end
    reaper.DeleteTrack(tr)
    return { deleted_index = idx1, deleted_name = nm }
  end)
end

local function ensure_send(src_tr, dst_tr, vol_db, pan, mode_str, is_sidechain)
  if is_sidechain then
    local nch = reaper.GetMediaTrackInfo_Value(dst_tr, "I_NCHAN")
    if nch < 4 then
      reaper.SetMediaTrackInfo_Value(dst_tr, "I_NCHAN", 4)
    end
  end
  local target_dstchan = is_sidechain and 2 or 0
  local send_idx = nil
  local cnt = reaper.GetTrackNumSends(src_tr, 0)
  for s = 0, cnt - 1 do
    local d = reaper.GetTrackSendInfo_Value(src_tr, 0, s, "P_DESTTRACK")
    local dc = math.floor(reaper.GetTrackSendInfo_Value(src_tr, 0, s, "I_DSTCHAN"))
    if d == dst_tr and dc == target_dstchan then
      send_idx = s
      break
    end
  end
  if send_idx == nil then
    send_idx = reaper.CreateTrackSend(src_tr, dst_tr)
    if send_idx < 0 then
      error("REAPER CreateTrackSend failed")
    end
  end
  reaper.SetTrackSendInfo_Value(src_tr, 0, send_idx, "D_VOL", db_to_linear(vol_db or 0.0))
  reaper.SetTrackSendInfo_Value(src_tr, 0, send_idx, "D_PAN", pan or 0.0)
  reaper.SetTrackSendInfo_Value(src_tr, 0, send_idx, "I_DSTCHAN", target_dstchan)
  local smode = 0
  if mode_str == "pre_fx" then smode = 1 elseif mode_str == "pre_fader" then smode = 3 end
  reaper.SetTrackSendInfo_Value(src_tr, 0, send_idx, "I_SENDMODE", smode)
  if is_sidechain then
    local cur_midi = math.floor(reaper.GetTrackSendInfo_Value(src_tr, 0, send_idx, "I_MIDIFLAGS"))
    reaper.SetTrackSendInfo_Value(src_tr, 0, send_idx, "I_MIDIFLAGS", (cur_midi & (~31)) | 31)
  end
  return send_idx
end

function HANDLERS.manage_track_send(params)
  return with_undo("Manage Track Send", function()
    local src_tr, _, src_nm = resolve_track(params.source_track)
    local dst_tr, _, dst_nm = resolve_track(params.dest_track)
    if params.action == "remove" then
      local removed = 0
      local want_dstchan = params.sidechain and 2 or 0
      for s = reaper.GetTrackNumSends(src_tr, 0) - 1, 0, -1 do
        local d = reaper.GetTrackSendInfo_Value(src_tr, 0, s, "P_DESTTRACK")
        local dc = math.floor(reaper.GetTrackSendInfo_Value(src_tr, 0, s, "I_DSTCHAN"))
        if d == dst_tr and dc == want_dstchan then
          reaper.RemoveTrackSend(src_tr, 0, s)
          removed = removed + 1
        end
      end
      return { removed = removed, source = src_nm, dest = dst_nm }
    end
    local s_idx = ensure_send(
      src_tr, dst_tr,
      tonumber(params.volume_db) or 0.0,
      tonumber(params.pan) or 0.0,
      params.mode or "post_fader",
      params.sidechain and true or false
    )
    return { send_index = s_idx, source = src_nm, dest = dst_nm, sidechain = params.sidechain and true or false }
  end)
end

function HANDLERS.create_fx_return_bus(params)
  return with_undo("Create FX Return Bus: " .. tostring(params.name), function()
    local idx0 = reaper.CountTracks(0)
    reaper.InsertTrackAtIndex(idx0, true)
    local bus_tr = reaper.GetTrack(0, idx0)
    reaper.GetSetMediaTrackInfo_String(bus_tr, "P_NAME", tostring(params.name), true)

    local eff = params.effect_type
    if eff == "reverb" then
      local fx = reaper.TrackFX_AddByName(bus_tr, "ReaVerbate", false, -1)
      if fx < 0 then error("Failed to load ReaVerbate on FX return") end
      reaper.TrackFX_SetParam(bus_tr, fx, 0, 1.0) -- Wet 0 dB unity
      reaper.TrackFX_SetParam(bus_tr, fx, 1, 0.0) -- Dry -inf silence
      Bridge.bisect_display(bus_tr, fx, 2, 58.0)  -- Room size
      Bridge.bisect_display(bus_tr, fx, 3, 55.0)  -- Dampening
      Bridge.bisect_display(bus_tr, fx, 5, 22.0)  -- Pre-delay ms
      Bridge.bisect_display(bus_tr, fx, 6, 7500.0) -- Lowpass Hz
      Bridge.bisect_display(bus_tr, fx, 7, 180.0)  -- Hipass Hz
    else
      local fx = reaper.TrackFX_AddByName(bus_tr, "ReaDelay", false, -1)
      if fx < 0 then error("Failed to load ReaDelay on FX return") end
      reaper.TrackFX_SetParam(bus_tr, fx, 0, 1.0) -- Wet 0 dB unity
      reaper.TrackFX_SetParam(bus_tr, fx, 1, 0.0) -- Dry -inf silence
      if eff == "slapback" then
        Bridge.bisect_display(bus_tr, fx, 3, 100.0) -- 100 ms slap
        reaper.TrackFX_SetParam(bus_tr, fx, 4, 0.0) -- musical off
        reaper.TrackFX_SetParam(bus_tr, fx, 5, 0.0) -- feedback off
      else
        reaper.TrackFX_SetParam(bus_tr, fx, 3, 0.0)      -- free-time off
        reaper.TrackFX_SetParam(bus_tr, fx, 4, 2.0 / 256.0) -- quarter note
        reaper.TrackFX_SetParam(bus_tr, fx, 5, db_to_linear(-11.0)) -- gentle feedback
      end
      Bridge.bisect_display(bus_tr, fx, 6, 5500.0) -- Lowpass Hz
      Bridge.bisect_display(bus_tr, fx, 7, 160.0)  -- Hipass Hz
    end

    local wired = make_array({})
    local sources = params.source_tracks or {}
    for i = 1, #sources do
      local src_tr, _, src_nm = resolve_track(sources[i])
      ensure_send(src_tr, bus_tr, tonumber(params.send_db) or -12.0, 0.0, "post_fader", false)
      wired[#wired + 1] = src_nm
    end

    return {
      bus_track_index = idx0 + 1,
      bus_name = tostring(params.name),
      effect_type = eff,
      wired_sources = wired,
    }
  end)
end

function HANDLERS.import_audio_to_track(params)
  return with_undo("Import Audio File", function()
    local tr, idx1, nm = resolve_track(params.track)
    reaper.SetOnlyTrackSelected(tr)
    reaper.SetEditCurPos(tonumber(params.position_sec) or 0.0, false, false)
    local ok = reaper.InsertMedia(params.file_path, 0)
    if ok == 0 then
      error("REAPER InsertMedia failed for path: " .. tostring(params.file_path))
    end
    return { track_index = idx1, track_name = nm, file_path = params.file_path }
  end)
end

function HANDLERS.list_jsfx(_params)
  local found = make_array({})
  local seen = {}

  local function scan_effects_tree(base_dir, rel_prefix)
    reaper.EnumerateFiles(base_dir, -1)
    local fi = 0
    while fi < 300 and #found < 400 do
      local fn = reaper.EnumerateFiles(base_dir, fi)
      if not fn then break end
      if not fn:match("%.jsfx%-inc$") and not fn:match("%.png$") and not fn:match("%.txt$") then
        local rel = (rel_prefix ~= "" and (rel_prefix .. "/" .. fn) or fn)
        local key = rel:lower()
        if not seen[key] then
          seen[key] = true
          found[#found + 1] = "JS: " .. rel
        end
      end
      fi = fi + 1
    end

    reaper.EnumerateSubdirectories(base_dir, -1)
    local di = 0
    while di < 100 and #found < 400 do
      local sub = reaper.EnumerateSubdirectories(base_dir, di)
      if not sub then break end
      local next_rel = (rel_prefix ~= "" and (rel_prefix .. "/" .. sub) or sub)
      scan_effects_tree(join_path(base_dir, sub), next_rel)
      di = di + 1
    end
  end

  local res_dir = reaper.GetResourcePath()
  if res_dir and res_dir ~= "" then
    scan_effects_tree(join_path(res_dir, "Effects"), "")
  end
  local exe_dir = reaper.GetExePath()
  if exe_dir and exe_dir ~= "" then
    scan_effects_tree(join_path(join_path(exe_dir, "InstallData"), "Effects"), "")
  end
  return { jsfx = found }
end

function HANDLERS.get_track_fx_chain(params)
  local tr, idx1, nm = resolve_track(params.track)
  local chain = make_array({})
  local fxc = reaper.TrackFX_GetCount(tr)
  for f = 0, fxc - 1 do
    chain[#chain + 1] = dump_fx_summary(tr, f, params.include_all_params and true or false)
  end
  return { track_index = idx1, track_name = nm, fx_chain = chain }
end

local function ensure_reaeq_band_slot(tr, fx, target_bt, target_bi, claimed_slots)
  if reaper.TrackFX_SetEQBandEnabled(tr, fx, target_bt, target_bi, true) then
    -- Mark physical slot corresponding to (target_bt, target_bi) as claimed
    local total_p = reaper.TrackFX_GetNumParams(tr, fx)
    for slot = 0, math.floor(total_p / 3) - 1 do
      local ok_g, bt_out, bi_out = reaper.TrackFX_GetEQParam(tr, fx, slot * 3)
      if ok_g and bt_out == target_bt and bi_out == target_bi then
        claimed_slots[slot] = true
        return true
      end
    end
    return true
  end

  -- Need to reassign an unclaimed slot (or append a new slot) via BANDTYPE<n>
  local slot_count = 0
  while slot_count < 32 do
    local ok_t = reaper.TrackFX_GetNamedConfigParm(tr, fx, "BANDTYPE" .. tostring(slot_count))
    if not ok_t then break end
    slot_count = slot_count + 1
  end

  local candidate_slot = nil
  for s = 0, slot_count - 1 do
    if not claimed_slots[s] then
      local ok_e, en_val = reaper.TrackFX_GetNamedConfigParm(tr, fx, "BANDENABLED" .. tostring(s))
      if ok_e and en_val == "0" then
        candidate_slot = s
        break
      end
    end
  end
  if candidate_slot == nil then
    for s = 0, slot_count - 1 do
      if not claimed_slots[s] then
        local norm_gain = reaper.TrackFX_GetParamNormalized(tr, fx, s * 3 + 1)
        if math.abs(norm_gain - 0.5) < 0.005 then
          candidate_slot = s
          break
        end
      end
    end
  end
  if candidate_slot == nil then
    candidate_slot = slot_count
  end

  -- Probe BANDTYPE codes (0..10) and verify via TrackFX_GetEQParam that ReaEQ reports target_bt
  local matched = false
  for code = 0, 10 do
    reaper.TrackFX_SetNamedConfigParm(tr, fx, "BANDTYPE" .. tostring(candidate_slot), tostring(code))
    local ok_g, got_bt = reaper.TrackFX_GetEQParam(tr, fx, candidate_slot * 3)
    if ok_g and got_bt == target_bt then
      matched = true
      break
    end
  end
  if not matched then
    return false
  end
  reaper.TrackFX_SetNamedConfigParm(tr, fx, "BANDENABLED" .. tostring(candidate_slot), "1")
  claimed_slots[candidate_slot] = true
  return true
end

function HANDLERS.configure_reaeq(params)
  return with_undo("Configure ReaEQ", function()
    local tr, idx1, nm = resolve_track(params.track)
    local fx
    if params.fx_index ~= nil then
      fx = find_or_add_fx(tr, "ReaEQ", params.fx_index)
    else
      fx = reaper.TrackFX_GetEQ(tr, true)
      if fx < 0 then
        fx = find_or_add_fx(tr, "ReaEQ", nil)
      end
    end

    if params.replace_existing_bands then
      local s = 0
      while s < 32 do
        local ok_t = reaper.TrackFX_GetNamedConfigParm(tr, fx, "BANDTYPE" .. tostring(s))
        if not ok_t then break end
        reaper.TrackFX_SetNamedConfigParm(tr, fx, "BANDENABLED" .. tostring(s), "0")
        s = s + 1
      end
    end

    if params.master_gain_db ~= nil then
      reaper.TrackFX_SetEQParam(tr, fx, -1, 0, 0, tonumber(params.master_gain_db), false)
    end

    local claimed_slots = {}
    for _, b in ipairs(params.bands or {}) do
      local bt = math.floor(tonumber(b.band_type_id))
      local bi = math.floor(tonumber(b.band_index) or 0)
      local want_en = (b.enabled ~= false)
      if want_en then
        local ready = ensure_reaeq_band_slot(tr, fx, bt, bi, claimed_slots)
        if not ready then
          error("Failed to allocate ReaEQ band slot for band_type_id=" .. tostring(bt) .. " index=" .. tostring(bi))
        end
        local ok_en = reaper.TrackFX_SetEQBandEnabled(tr, fx, bt, bi, true)
        local ok_f = reaper.TrackFX_SetEQParam(tr, fx, bt, bi, 0, tonumber(b.freq_hz), false)
        local ok_g = reaper.TrackFX_SetEQParam(tr, fx, bt, bi, 1, tonumber(b.gain_db), false)
        local ok_q = reaper.TrackFX_SetEQParam(tr, fx, bt, bi, 2, tonumber(b.bandwidth_oct), false)
        if not (ok_en and ok_f and ok_g and ok_q) then
          error("ReaEQ parameter write failed for band_type_id=" .. tostring(bt) .. " index=" .. tostring(bi))
        end
      else
        reaper.TrackFX_SetEQBandEnabled(tr, fx, bt, bi, false)
      end
    end

    return {
      track_index = idx1,
      track_name = nm,
      fx = dump_fx_summary(tr, fx, true),
    }
  end)
end

function HANDLERS.configure_reacomp(params)
  return with_undo("Configure ReaComp", function()
    local tr, idx1, nm = resolve_track(params.track)
    local fx = find_or_add_fx(tr, "ReaComp", params.fx_index)

    reaper.TrackFX_SetParam(tr, fx, 0, tonumber(params.threshold_linear))
    reaper.TrackFX_SetParamNormalized(tr, fx, 1, tonumber(params.ratio_norm))
    Bridge.bisect_display(tr, fx, 2, tonumber(params.attack_ms))
    Bridge.bisect_display(tr, fx, 3, tonumber(params.release_ms))
    Bridge.bisect_display(tr, fx, 4, tonumber(params.precomp_ms))
    Bridge.bisect_display(tr, fx, 6, tonumber(params.lowpass_hz))
    Bridge.bisect_display(tr, fx, 7, tonumber(params.hipass_hz))
    Bridge.bisect_display(tr, fx, 13, tonumber(params.rms_ms))
    reaper.TrackFX_SetParamNormalized(tr, fx, 14, tonumber(params.knee_norm))
    reaper.TrackFX_SetParamNormalized(tr, fx, 15, tonumber(params.auto_makeup_norm))
    reaper.TrackFX_SetParam(tr, fx, 11, tonumber(params.wet_linear))
    if params.dry_linear ~= nil then
      reaper.TrackFX_SetParam(tr, fx, 10, tonumber(params.dry_linear))
    end

    if params.sidechain_from_track ~= nil and tostring(params.sidechain_from_track) ~= "" then
      local src_tr = resolve_track(params.sidechain_from_track)
      ensure_send(src_tr, tr, 0.0, 0.0, "post_fader", true)
      -- Select Auxiliary Input L+R on SignIn (param 8), preferring L+R stereo pair
      local chosen = nil
      for step = 0, 24 do
        local probe = step / 24.0
        local _, lbl = reaper.TrackFX_FormatParamValueNormalized(tr, fx, 8, probe, "")
        local low_lbl = lbl and lbl:lower() or ""
        if low_lbl:find("aux", 1, true) and low_lbl:find("l+r", 1, true) then
          chosen = probe
          break
        elseif chosen == nil and low_lbl:find("aux", 1, true) then
          chosen = probe
        end
      end
      if chosen == nil then
        error("Could not locate Auxiliary Input option on ReaComp detector input")
      end
      reaper.TrackFX_SetParamNormalized(tr, fx, 8, chosen)
    end

    return {
      track_index = idx1,
      track_name = nm,
      fx = dump_fx_summary(tr, fx, true),
    }
  end)
end

function HANDLERS.configure_reagate(params)
  return with_undo("Configure ReaGate", function()
    local tr, idx1, nm = resolve_track(params.track)
    local fx = find_or_add_fx(tr, "ReaGate", params.fx_index)

    reaper.TrackFX_SetParam(tr, fx, 0, tonumber(params.threshold_linear))
    Bridge.bisect_display(tr, fx, 1, tonumber(params.attack_ms))
    Bridge.bisect_display(tr, fx, 2, tonumber(params.release_ms))
    Bridge.bisect_display(tr, fx, 3, tonumber(params.pre_open_ms))
    Bridge.bisect_display(tr, fx, 4, tonumber(params.hold_ms))
    Bridge.bisect_display(tr, fx, 5, tonumber(params.lowpass_hz))
    Bridge.bisect_display(tr, fx, 6, tonumber(params.hipass_hz))
    reaper.TrackFX_SetParam(tr, fx, 12, tonumber(params.hysteresis_linear))
    if params.dry_linear ~= nil then
      reaper.TrackFX_SetParam(tr, fx, 9, tonumber(params.dry_linear))
    end

    return {
      track_index = idx1,
      track_name = nm,
      fx = dump_fx_summary(tr, fx, true),
    }
  end)
end

function HANDLERS.configure_realimit(params)
  return with_undo("Configure ReaLimit", function()
    local tr, idx1, nm = resolve_track(params.track)
    local fx = find_or_add_fx(tr, "ReaLimit", params.fx_index)

    Bridge.bisect_display(tr, fx, 0, tonumber(params.threshold_db))
    Bridge.bisect_display(tr, fx, 1, tonumber(params.ceiling_db))
    Bridge.bisect_display(tr, fx, 2, tonumber(params.release_db_per_sec))

    return {
      track_index = idx1,
      track_name = nm,
      fx = dump_fx_summary(tr, fx, true),
    }
  end)
end

function HANDLERS.configure_readelay(params)
  return with_undo("Configure ReaDelay", function()
    local tr, idx1, nm = resolve_track(params.track)
    local fx = find_or_add_fx(tr, "ReaDelay", params.fx_index)

    reaper.TrackFX_SetParam(tr, fx, 0, tonumber(params.wet_linear))
    reaper.TrackFX_SetParam(tr, fx, 1, tonumber(params.dry_linear))
    reaper.TrackFX_SetParamNormalized(tr, fx, 2, 1.0)
    if params.use_musical then
      reaper.TrackFX_SetParam(tr, fx, 3, 0.0)
      reaper.TrackFX_SetParam(tr, fx, 4, tonumber(params.musical_raw))
    else
      Bridge.bisect_display(tr, fx, 3, tonumber(params.free_time_ms))
      reaper.TrackFX_SetParam(tr, fx, 4, 0.0)
    end
    reaper.TrackFX_SetParam(tr, fx, 5, tonumber(params.feedback_linear))
    Bridge.bisect_display(tr, fx, 6, tonumber(params.lowpass_hz))
    Bridge.bisect_display(tr, fx, 7, tonumber(params.hipass_hz))
    reaper.TrackFX_SetParamNormalized(tr, fx, 9, tonumber(params.stereo_width_norm))
    reaper.TrackFX_SetParamNormalized(tr, fx, 11, tonumber(params.pan_norm))

    return {
      track_index = idx1,
      track_name = nm,
      fx = dump_fx_summary(tr, fx, true),
    }
  end)
end

function HANDLERS.configure_reaverbate(params)
  return with_undo("Configure ReaVerbate", function()
    local tr, idx1, nm = resolve_track(params.track)
    local fx = find_or_add_fx(tr, "ReaVerbate", params.fx_index)

    reaper.TrackFX_SetParam(tr, fx, 0, tonumber(params.wet_linear))
    reaper.TrackFX_SetParam(tr, fx, 1, tonumber(params.dry_linear))
    Bridge.bisect_display(tr, fx, 2, tonumber(params.room_size))
    Bridge.bisect_display(tr, fx, 3, tonumber(params.dampening))
    Bridge.bisect_display(tr, fx, 4, tonumber(params.stereo_width))
    Bridge.bisect_display(tr, fx, 5, tonumber(params.initial_delay_ms))
    Bridge.bisect_display(tr, fx, 6, tonumber(params.lowpass_hz))
    Bridge.bisect_display(tr, fx, 7, tonumber(params.hipass_hz))

    return {
      track_index = idx1,
      track_name = nm,
      fx = dump_fx_summary(tr, fx, true),
    }
  end)
end

function HANDLERS.manage_fx(params)
  return with_undo("Manage FX: " .. tostring(params.action), function()
    local tr, idx1, nm = resolve_track(params.track)
    local act = params.action
    local fxc = reaper.TrackFX_GetCount(tr)
    if act == "add" then
      local fx = reaper.TrackFX_AddByName(tr, tostring(params.fx_name), false, -1)
      if fx < 0 then
        error("Could not add FX: " .. tostring(params.fx_name))
      end
      return { track_index = idx1, track_name = nm, fx = dump_fx_summary(tr, fx, false) }
    elseif act == "remove" then
      if params.fx_index == nil then error("fx_index is required for action='remove'") end
      local fx = math.floor(tonumber(params.fx_index))
      local ok = reaper.TrackFX_Delete(tr, fx)
      if not ok then
        error("Failed to remove FX index " .. tostring(fx))
      end
      return { track_index = idx1, removed_fx_index = fx }
    elseif act == "set_enabled" then
      if params.fx_index == nil or params.enabled == nil then
        error("fx_index and enabled (boolean) are required for action='set_enabled'")
      end
      local fx = math.floor(tonumber(params.fx_index))
      if fx < 0 or fx >= fxc then
        error("fx_index " .. tostring(fx) .. " out of range")
      end
      reaper.TrackFX_SetEnabled(tr, fx, params.enabled and true or false)
      return { track_index = idx1, fx_index = fx, enabled = reaper.TrackFX_GetEnabled(tr, fx) }
    elseif act == "move" then
      if params.fx_index == nil or params.dest_index == nil then
        error("fx_index and dest_index are required for action='move'")
      end
      local src_fx = math.floor(tonumber(params.fx_index))
      local dst_fx = math.floor(tonumber(params.dest_index))
      if src_fx < 0 or src_fx >= fxc or dst_fx < 0 or dst_fx >= fxc then
        error("fx_index or dest_index out of range")
      end
      reaper.TrackFX_CopyToTrack(tr, src_fx, tr, dst_fx, true)
      return { track_index = idx1, moved_from = src_fx, moved_to = dst_fx }
    end
    error("Unsupported manage_fx action: " .. tostring(act))
  end)
end

function HANDLERS.set_fx_params(params)
  return with_undo("Set FX Parameters", function()
    local tr, idx1, nm = resolve_track(params.track)
    local fx = math.floor(tonumber(params.fx_index))
    local results = make_array({})
    for _, item in ipairs(params.params or {}) do
      local key = item.param ~= nil and item.param or item.name_or_index
      local pidx = find_param_index(tr, fx, key)
      local disp
      if item.target_display ~= nil then
        disp = Bridge.bisect_display(tr, fx, pidx, tonumber(item.target_display))
      elseif item.normalized ~= nil then
        reaper.TrackFX_SetParamNormalized(tr, fx, pidx, tonumber(item.normalized))
        local _, d = reaper.TrackFX_GetFormattedParamValue(tr, fx, pidx, "")
        disp = d
      elseif item.raw ~= nil then
        reaper.TrackFX_SetParam(tr, fx, pidx, tonumber(item.raw))
        local _, d = reaper.TrackFX_GetFormattedParamValue(tr, fx, pidx, "")
        disp = d
      else
        error("Each param item requires target_display, normalized, or raw")
      end
      local _, pnm = reaper.TrackFX_GetParamName(tr, fx, pidx, "")
      results[#results + 1] = { index = pidx, name = pnm or "", display = disp or "" }
    end
    return { track_index = idx1, track_name = nm, fx_index = fx, updated = results }
  end)
end

function HANDLERS.render_stem_temp(params)
  local tr, idx1, nm = resolve_track(params.track)
  local is_master = (tr == reaper.GetMasterTrack(0))
  local stage = params.stage or "post_fx"

  -- RENDER_SETTINGS: 0 = Master mix; (2 | 8192) = Selected track stems only, pre-fader (isolates FX chain input/output!)
  local info = execute_render_guarded({
    output_path = params.output_path,
    format_b64 = WAV_32F_B64,
    render_settings = is_master and 0 or (2 | 8192),
    start_sec = params.start_sec,
    end_sec = params.end_sec,
    setup_tracks = function()
      if not is_master then
        reaper.SetOnlyTrackSelected(tr)
        if stage == "pre_fx" then
          reaper.SetMediaTrackInfo_Value(tr, "I_FXEN", 0)
        end
      elseif stage == "pre_fx" then
        reaper.SetMediaTrackInfo_Value(reaper.GetMasterTrack(0), "I_FXEN", 0)
      end
    end,
  })
  info.track_index = idx1
  info.track_name = nm
  info.stage = stage
  return info
end

function HANDLERS.render_mix(params)
  local info = execute_render_guarded({
    output_path = params.output_path,
    format_b64 = WAV_24P_B64,
    render_settings = 0,
    bounds = params.bounds,
    start_sec = params.start_sec,
    end_sec = params.end_sec,
    sample_rate = params.sample_rate,
    normalize_lufs = params.normalize_lufs,
  })
  return info
end

function HANDLERS.render_stems(params)
  local out_dir = params.output_dir
  reaper.RecursiveCreateDirectory(out_dir, 0)
  local targets = params.tracks
  local track_refs = {}
  if targets and #targets > 0 then
    for i = 1, #targets do
      track_refs[#track_refs + 1] = targets[i]
    end
  else
    local cnt = reaper.CountTracks(0)
    for i = 1, cnt do
      local tr = reaper.GetTrack(0, i - 1)
      if reaper.GetMediaTrackInfo_Value(tr, "B_MUTE") == 0 then
        track_refs[#track_refs + 1] = i
      end
    end
  end

  local rendered = make_array({})
  local used_names = {}
  for _, ref in ipairs(track_refs) do
    local tr, idx1, nm = resolve_track(ref)
    -- Preserve UTF-8 accented letters while replacing illegal Windows filesystem chars
    local safe = (nm ~= "" and nm or ("Track_" .. tostring(idx1))):gsub('[%z\1-\31<>:"/\\|%?%*]', "_"):gsub("^%s+", ""):gsub("%s+$", "")
    if safe == "" then safe = "Track_" .. tostring(idx1) end
    used_names[safe] = (used_names[safe] or 0) + 1
    local stem_label = used_names[safe] == 1 and safe or (safe .. "_" .. tostring(used_names[safe]))
    local out_file = join_path(out_dir, stem_label .. ".wav")

    local r = execute_render_guarded({
      output_path = out_file,
      format_b64 = WAV_24P_B64,
      render_settings = 2, -- Stems only (post-fader)
      setup_tracks = function()
        reaper.SetOnlyTrackSelected(tr)
      end,
    })
    rendered[#rendered + 1] = {
      track_index = idx1,
      track_name = nm,
      output_path = r.output_path,
      size_bytes = r.size_bytes,
    }
  end
  return { output_dir = out_dir, stems = rendered }
end

Bridge.HANDLERS = HANDLERS

function Bridge.dispatch(req)
  local op = req and req.op
  local handler = op and HANDLERS[op]
  if not handler then
    return { id = req and req.id or "", ok = false, error = "Unknown IPC operation: " .. tostring(op) }
  end
  local ok, data_or_err = xpcall(function()
    return handler(req.params or {})
  end, function(e) return tostring(e) end)

  if ok then
    return { id = req.id, ok = true, data = data_or_err }
  else
    return { id = req.id, ok = false, error = data_or_err }
  end
end

-- ============================================================================
-- Main Background Defer Loop (inside REAPER 7.86+)
-- ============================================================================

if _G.REAPER_MCP_TEST_MODE then
  return Bridge
end

local ipc_root = get_ipc_dir()
local requests_dir = join_path(ipc_root, "requests")
local responses_dir = join_path(ipc_root, "responses")
local renders_dir = join_path(ipc_root, "renders")
local heartbeat_file = join_path(ipc_root, "heartbeat.json")

reaper.RecursiveCreateDirectory(requests_dir, 0)
reaper.RecursiveCreateDirectory(responses_dir, 0)
reaper.RecursiveCreateDirectory(renders_dir, 0)

if reaper.set_action_options then
  reaper.set_action_options(1 | 4) -- Terminate if re-triggered + report toggle ON
end

local last_hb_time = 0.0

local function write_heartbeat()
  local _, proj_name = reaper.GetSetProjectInfo_String(0, "PROJECT_NAME", "", false)
  atomic_write_json(heartbeat_file, {
    timestamp = os.time(),
    precise_time = reaper.time_precise(),
    reaper_version = reaper.GetAppVersion(),
    project_name = proj_name or "",
    project_path = reaper.GetProjectPath("") or "",
    tempo_bpm = reaper.Master_GetTempo(),
    sample_rate = reaper.GetSetProjectInfo(0, "PROJECT_SRATE", 0, false),
    track_count = reaper.CountTracks(0),
    is_playing = (reaper.GetPlayState() & 1) ~= 0,
  })
end

local function process_pending_requests()
  reaper.EnumerateFiles(requests_dir, -1) -- Invalidate REAPER directory cache
  local pending = {}
  local idx = 0
  while idx < 64 do
    local fn = reaper.EnumerateFiles(requests_dir, idx)
    if not fn then break end
    if fn:match("^req_.*%.json$") then
      pending[#pending + 1] = fn
    end
    idx = idx + 1
  end
  table.sort(pending)

  for i = 1, #pending do
    local req_path = join_path(requests_dir, pending[i])
    local raw = read_file_text(req_path)
    os.remove(req_path)
    if raw and #raw > 0 then
      local dec_ok, req_tbl = pcall(Bridge.json_decode, raw)
      local res_tbl
      if dec_ok and type(req_tbl) == "table" then
        res_tbl = Bridge.dispatch(req_tbl)
      else
        local fallback_id = pending[i]:match("^req_(.*)%.json$") or "unknown"
        res_tbl = { id = fallback_id, ok = false, error = "Invalid request JSON: " .. tostring(req_tbl) }
      end
      local res_path = join_path(responses_dir, "res_" .. tostring(res_tbl.id) .. ".json")
      atomic_write_json(res_path, res_tbl)
    end
  end
end

local function main_loop()
  local now = reaper.time_precise()
  if now - last_hb_time >= 1.0 then
    write_heartbeat()
    last_hb_time = now
  end
  process_pending_requests()
  reaper.defer(main_loop)
end

reaper.atexit(function()
  if reaper.set_action_options then
    reaper.set_action_options(8) -- Report toggle OFF
  end
  os.remove(heartbeat_file)
end)

write_heartbeat()
last_hb_time = reaper.time_precise()
reaper.defer(main_loop)

-- MAME の中で動き、決めた操作をして、毎フレームの画面の値を書く。other_emu.py が -autoboot_script で渡す。
-- 受け取る物（環境変数）：T_OUT＝書く先、T_END＝終わりのフレーム、T_KEYS＝「ボタンの名前:始め:長さ,…」
-- 書く物：1 行目は「bios 値」（CPU から見えた $E000〜$FFFF の値。違う BIOS を読んでいないかを other_emu.py が見る）。その後は 1 フレームに 1 行「フレーム 画面の値」。画面の値は 4 フレームに 1 回だけ計算し、ほかは 0（毎回だと遅いため）。終わりに last.png を撮る。
local m = manager.machine
local scr = m.screens[":screen"]
for _, v in pairs(m.screens) do scr = scr or v end       -- 画面の名前が違う版のため、無ければ初めの画面を使う
-- MAME のボタンの名前を、操作で使う短い名前に結び付ける
local NAME = { ["P1 Start"] = "START", ["1 Player Start"] = "START", ["P1 Select"] = "SELECT", ["P1 A"] = "A", ["P1 B"] = "B",
  ["P1 Up"] = "UP", ["P1 Down"] = "DOWN", ["P1 Left"] = "LEFT", ["P1 Right"] = "RIGHT" }
local F = {}
for pn, p in pairs(m.ioport.ports) do
  for fn, f in pairs(p.fields) do
    if fn == "Change Disk Side" then F.SIDE = f                   -- 面を替えるボタン
    elseif (pn:find("ctrl1") or pn:find("P1")) and NAME[fn] then F[NAME[fn]] = f end
  end
end
local keys = {}
for n, s, l in os.getenv("T_KEYS"):gmatch("(%w+):(%d+):(%d+)") do
  if not F[n] then error("ボタンが見つかりません：" .. n) end      -- 黙って飛ばすと、操作なしの結果を正しいと取り違える
  keys[#keys + 1] = { F[n], tonumber(s), tonumber(l) }
end
local out, last, t = io.open(os.getenv("T_OUT"), "w"), tonumber(os.getenv("T_END")), 0
-- 画面の全部の点から 1 つの値を作る（4 バイトずつ、31 を掛けて足す。48 ビットに収める）
local function sum(s)
  local h = 0
  for i = 1, #s - 3, 4 do h = (h * 31 + string.unpack("<I4", s, i)) & 0xffffffffffff end
  return h
end
out:write(string.format("bios %x\n", sum(m.devices[":maincpu"].spaces["program"]:read_range(0xe000, 0xffff, 8))))
-- 変数 sub に入れておく（入れないと、MAME がこの呼び出しを片付けてしまう）
sub = emu.add_machine_frame_notifier(function()
  t = t + 1
  for _, k in ipairs(keys) do
    if t == k[2] then k[1]:set_value(1) elseif t == k[2] + k[3] then k[1]:set_value(0) end
  end
  out:write(string.format("%d %x\n", t, t % 4 == 0 and sum(scr:pixels()) or 0))
  if t >= last then scr:snapshot("last.png"); out:close(); m:exit() end
end)

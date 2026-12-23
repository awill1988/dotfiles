local colorscheme = require("helpers.colorscheme")

local palette = {
	"#282828",
	"#3c3836",
	"#504945",
	"#665c54",
	"#bdae93",
	"#d5c4a1",
	"#ebdbb2",
	"#fbf1c7",
	"#fb4934",
	"#fe8019",
	"#fabd2f",
	"#b8bb26",
	"#8ec07c",
	"#83a598",
	"#d3869b",
	"#d65d0e",
}

for index, color in ipairs(palette) do
	vim.env[string.format("NVIM_THEME_BASE%02X", index - 1)] = color
end
vim.env.ACTIVE_THEME = "gruvbox-dark"
vim.env.NVIM_THEME_POLARITY = "dark"

vim.g.colors_name = nil
colorscheme.apply()

local normal = vim.api.nvim_get_hl(0, { name = "Normal", link = false })
assert(vim.o.background == "dark", "configured polarity was not applied")
assert(vim.g.colors_name == "gruvbox-dark", "managed theme name was not applied")
assert(normal.bg == tonumber("282828", 16), "managed background color was not applied")

-- Light mode resolution test
for index = 0, 15 do
	vim.env[string.format("NVIM_THEME_BASE%02X", index)] = nil
end
vim.env.ACTIVE_THEME = "gruvbox-light"
vim.env.NVIM_THEME_POLARITY = nil
vim.g.colors_name = nil

colorscheme.apply()
assert(vim.o.background == "light", "light polarity was not detected for active light theme")
assert(vim.g.colors_name == "gruvbox-light", "gruvbox-light theme name was not resolved")

local jobstart = vim.fn.jobstart
local toggle_command
vim.fn.jobstart = function(command, options)
	toggle_command = command
	vim.env.ACTIVE_THEME = "catppuccin-latte"
	options.on_exit(1, 0)
	return 1
end
colorscheme.toggle()
vim.fn.jobstart = jobstart
assert(vim.deep_equal(toggle_command, { "theme-switch", "toggle-mode" }), "toggle must use the shared selector")
assert(vim.g.colors_name == "catppuccin-latte", "toggle must apply the completed selection")

local runtime = vim.fn.expand("~/.local/state/theme/theme.json")
if vim.env.THEME_TEST_HOME == vim.env.HOME then
	vim.fn.mkdir(vim.fn.fnamemodify(runtime, ":h"), "p")
	local selected = {}
	for index, color in ipairs(palette) do
		selected[string.format("base%02X", index - 1)] = color
		vim.env[string.format("NVIM_THEME_BASE%02X", index - 1)] = "#112233"
	end
	selected.base00 = "#F4EDE4"
	local snapshot = { slug = "atelier-light", polarity = "light", base16 = selected }
	vim.fn.writefile({ vim.json.encode(snapshot) }, runtime)
	colorscheme.apply()
	assert(vim.g.colors_name == "atelier-light" and vim.o.background == "light")
	assert(vim.api.nvim_get_hl(0, { name = "Normal", link = false }).bg == tonumber("F4EDE4", 16))
end

print("colorscheme-tests-ok")

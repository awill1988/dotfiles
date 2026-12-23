local colorscheme = require("helpers.colorscheme")

local state_file = vim.fn.expand("~/.local/state/theme/theme.json")
vim.fn.mkdir(vim.fn.fnamemodify(state_file, ":h"), "p")

local dark_palette = {
	base00 = "#142520",
	base01 = "#20352C",
	base02 = "#344D3F",
	base03 = "#A5B6AA",
	base04 = "#CCD0C3",
	base05 = "#F2EADC",
	base06 = "#F8F1E5",
	base07 = "#FFF8EE",
	base08 = "#ED9899",
	base09 = "#E0A77A",
	base0A = "#E0BC74",
	base0B = "#8FBEA0",
	base0C = "#85C3C1",
	base0D = "#9CB8DE",
	base0E = "#C6AAD6",
	base0F = "#E0A77A",
}

local light_palette = {
	base00 = "#F6F0E2",
	base01 = "#E9E1CC",
	base02 = "#D8E5D6",
	base03 = "#606C61",
	base04 = "#425348",
	base05 = "#243A30",
	base06 = "#1A2825",
	base07 = "#11151A",
	base08 = "#A53E49",
	base09 = "#95562C",
	base0A = "#835E19",
	base0B = "#286143",
	base0C = "#236C70",
	base0D = "#3A5F89",
	base0E = "#765282",
	base0F = "#95562C",
}

local function write_snapshot(slug, polarity, palette)
	local payload = {
		slug = slug,
		polarity = polarity,
		base16 = palette,
	}
	vim.fn.writefile({ vim.json.encode(payload) }, state_file)
end

-- Dark Christmas snapshot test
write_snapshot("evergreen-noel-dark", "dark", dark_palette)
vim.g.colors_name = nil
colorscheme.apply()

local normal_dark = vim.api.nvim_get_hl(0, { name = "Normal", link = false })
assert(vim.o.background == "dark", "dark polarity was not applied from theme.json")
assert(vim.g.colors_name == "evergreen-noel-dark", "evergreen-noel-dark was not applied")
assert(normal_dark.bg == tonumber("142520", 16), "dark background color was not applied")

-- Light Christmas snapshot test via toggle()
local jobstart = vim.fn.jobstart
local toggle_command
vim.fn.jobstart = function(command, options)
	toggle_command = command
	write_snapshot("evergreen-noel-light", "light", light_palette)
	options.on_exit(1, 0)
	return 1
end
colorscheme.toggle()
vim.fn.jobstart = jobstart

local normal_light = vim.api.nvim_get_hl(0, { name = "Normal", link = false })
assert(vim.deep_equal(toggle_command, { "theme", "toggle-mode" }), "toggle must invoke the `theme` CLI")
assert(vim.o.background == "light", "light polarity was not applied after toggle")
assert(vim.g.colors_name == "evergreen-noel-light", "evergreen-noel-light was not applied after toggle")
assert(normal_light.bg == tonumber("F6F0E2", 16), "light background color was not applied")

print("colorscheme-tests-ok")

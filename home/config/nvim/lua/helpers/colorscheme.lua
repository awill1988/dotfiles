local M = {}

local function read_file(path)
	local f = io.open(path, "r")
	if not f then
		return nil
	end
	local content = f:read("*a")
	f:close()
	return content
end

local function state_dir()
	return vim.fn.expand("~/.local/state/theme")
end

local function snapshot()
	local content = read_file(state_dir() .. "/theme.json")
	if not content or content == "" then
		return nil
	end
	local ok, data = pcall(vim.json.decode, content)
	if ok and type(data) == "table" and type(data.base16) == "table" and data.slug then
		return data
	end
	return nil
end

local function detect_polarity(base00, theme_name)
	if theme_name then
		local lower = theme_name:lower()
		if lower:find("light") or lower:find("latte") or lower:find("dawn") then
			return "light"
		elseif lower:find("dark") or lower:find("mocha") then
			return "dark"
		end
	end

	if base00 then
		local hex = base00:gsub("^#", "")
		if #hex == 6 then
			local r = tonumber(hex:sub(1, 2), 16) or 0
			local g = tonumber(hex:sub(3, 4), 16) or 0
			local b = tonumber(hex:sub(5, 6), 16) or 0
			local lum = 0.299 * r + 0.587 * g + 0.114 * b
			return lum > 128 and "light" or "dark"
		end
	end

	local env = vim.env.NVIM_THEME_POLARITY or os.getenv("NVIM_THEME_POLARITY")
	if env and env ~= "" then
		return env
	end

	return "dark"
end

local function apply_base16(palette)
	local ok_mini, mini = pcall(require, "mini.base16")
	if ok_mini and type(mini) == "table" and mini.setup then
		mini.setup({ palette = palette })
		return
	end

	local p = palette
	local highlights = {
		Normal = { fg = p.base05, bg = p.base00 },
		NormalFloat = { fg = p.base05, bg = p.base01 },
		Visual = { bg = p.base02 },
		Search = { fg = p.base01, bg = p.base0A },
		IncSearch = { fg = p.base01, bg = p.base09 },
		LineNr = { fg = p.base03, bg = p.base00 },
		CursorLine = { bg = p.base01 },
		CursorLineNr = { fg = p.base04, bold = true },
		StatusLine = { fg = p.base04, bg = p.base02 },
		StatusLineNC = { fg = p.base03, bg = p.base01 },
		Pmenu = { fg = p.base05, bg = p.base01 },
		PmenuSel = { fg = p.base01, bg = p.base05 },
		Comment = { fg = p.base03, italic = true },
		Constant = { fg = p.base09 },
		String = { fg = p.base0B },
		Identifier = { fg = p.base08 },
		Function = { fg = p.base0D },
		Statement = { fg = p.base0E },
		Keyword = { fg = p.base0E },
		PreProc = { fg = p.base0A },
		Type = { fg = p.base0A },
		Special = { fg = p.base0C },
		Error = { fg = p.base00, bg = p.base08 },
		Todo = { fg = p.base0A, bg = p.base01 },
	}
	for group, opts in pairs(highlights) do
		vim.api.nvim_set_hl(0, group, opts)
	end
end

function M.apply()
	local current = snapshot()
	local palette = current and current.base16 or nil
	local theme_name = (current and current.slug) or vim.env.ACTIVE_THEME or "evergreen-noel-dark"
	local polarity = (current and current.polarity)
		or vim.env.NVIM_THEME_POLARITY
		or detect_polarity(palette and palette.base00, theme_name)

	vim.opt.background = polarity

	local base16_path = vim.env.NVIM_THEME_BASE16_PATH or os.getenv("NVIM_THEME_BASE16_PATH")
	if base16_path and base16_path ~= "" then
		vim.opt.runtimepath:prepend(base16_path)
	end

	if palette then
		apply_base16(palette)
		vim.api.nvim_set_hl(0, "Normal", { bg = palette.base00, fg = palette.base05 })
	end

	vim.g.colors_name = theme_name
	pcall(vim.api.nvim_exec_autocmds, "ColorScheme", { pattern = theme_name, modeline = false })
end

function M.toggle()
	vim.fn.jobstart({ "theme", "toggle-mode" }, {
		on_exit = function(_, code)
			if code == 0 then
				M.apply()
			end
		end,
	})
end

function M.auto_sync()
	local current = snapshot()
	if current and (current.slug ~= vim.g.colors_name or current.polarity ~= vim.o.background) then
		M.apply()
	end
end

local watcher

function M.setup_auto_sync()
	local dir = state_dir()
	-- Watch the directory because `theme` replaces theme.json atomically.
	if not watcher and vim.fn.isdirectory(dir) == 1 then
		watcher = vim.uv.new_fs_event()
		if watcher then
			watcher:start(
				dir,
				{},
				vim.schedule_wrap(function(err, filename)
					if not err and filename == "theme.json" then
						M.apply()
					end
				end)
			)
		end
	end

	local group = vim.api.nvim_create_augroup("AutoThemeSync", { clear = true })
	vim.api.nvim_create_autocmd({ "FocusGained", "VimResume" }, {
		group = group,
		desc = "Auto-update theme when gaining focus or resuming",
		callback = function()
			M.auto_sync()
		end,
	})

	if vim.fn.exists(":ThemeReload") == 0 then
		vim.api.nvim_create_user_command("ThemeReload", function()
			M.apply()
			vim.notify(
				string.format("Theme reloaded: %s (%s)", vim.g.colors_name or "default", vim.o.background),
				vim.log.levels.INFO
			)
		end, { desc = "Reload active theme from ~/.local/state/theme/theme.json" })
	end
end

return M

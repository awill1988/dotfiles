local map = require("helpers.keys").map

map("n", "<leader>aa", "<cmd>AgentStreamAccept<cr>", "Accept external changes")
map("n", "<leader>ac", "<cmd>AgentStreamCancel<cr>", "Cancel agent task")
map("n", "<leader>ar", "<cmd>AgentStreamResume<cr>", "Resume agent task")
map("n", "<leader>ax", "<cmd>AgentStreamReject<cr>", "Reject manual external changes")
map("n", "<leader>aw", function()
	if vim.fn.getenv("TMUX") == vim.NIL or vim.fn.getenv("TMUX") == "" then
		vim.notify("Not running inside tmux; launch with `ws` or an agent CLI for tmux breakout.", vim.log.levels.WARN)
		return
	end
	vim.fn.system("agent-mux toggle-agent >/dev/null 2>&1")
end, "Toggle AI agent tmux split")
map("n", "]a", "<cmd>AgentStreamNextHunk<cr>", "Next external change")
map("n", "[a", "<cmd>AgentStreamPrevHunk<cr>", "Previous external change")

-- Blazingly fast way out of insert mode
map("i", "jk", "<esc>")

-- Quick access to some common actions
map("n", "<leader>fw", "<cmd>w<cr>", "Write")
map("n", "<leader>fa", "<cmd>wa<cr>", "Write all")
map("n", "<leader>fd", "<cmd>Dashboard<cr>", "Dashboard")
map("n", "<leader>qq", "<cmd>q<cr>", "Quit")
map("n", "<leader>qa", "<cmd>qa!<cr>", "Quit all")
map("n", "<leader>dw", "<cmd>close<cr>", "Window")

-- Diagnostic keymaps
map('n', 'gx', vim.diagnostic.open_float, "Show diagnostics under cursor")

-- Easier access to beginning and end of lines
map("n", "<M-h>", "^", "Go to beginning of line")
map("n", "<M-l>", "$", "Go to end of line")

-- <C-h/j/k/l> window/pane navigation is provided by vim-tmux-navigator
-- (see plugins/tmux-nav.lua) so the same keys cross into tmux panes.

-- Move with shift-arrows
map("n", "<S-Left>", "<C-w><S-h>", "Move window to the left")
map("n", "<S-Down>", "<C-w><S-j>", "Move window down")
map("n", "<S-Up>", "<C-w><S-k>", "Move window up")
map("n", "<S-Right>", "<C-w><S-l>", "Move window to the right")

-- Resize with arrows
map("n", "<C-Up>", ":resize +2<CR>")
map("n", "<C-Down>", ":resize -2<CR>")
map("n", "<C-Left>", ":vertical resize +2<CR>")
map("n", "<C-Right>", ":vertical resize -2<CR>")

-- Deleting buffers
local buffers = require("helpers.buffers")
map("n", "<leader>db", buffers.delete_this, "Current buffer")
map("n", "<leader>do", buffers.delete_others, "Other buffers")
map("n", "<leader>da", buffers.delete_all, "All buffers")

-- Navigate buffers
map("n", "<S-l>", ":bnext<CR>")
map("n", "<S-h>", ":bprevious<CR>")

-- Stay in indent mode
map("v", "<", "<gv")
map("v", ">", ">gv")

-- Switch between light and dark modes (system-wide & local)
map("n", "<leader>ut", function()
	require("helpers.colorscheme").toggle()
end, "Toggle between light and dark themes")

-- Clear after search
map("n", "<leader>ur", "<cmd>nohl<cr>", "Clear highlights")

-- Task runner
map("n", "<leader>t", function()
	local ok, overseer = pcall(require, "overseer")
	if not ok then
		vim.notify("overseer not available", vim.log.levels.WARN)
		return
	end
	overseer.run_task({}, function(task)
		if task then
			overseer.open({ enter = false })
		end
	end)
end, "Run task (dap-aware)")

# The resolver emits NUL-delimited data. Never evaluate project files as shell code.
_dotfiles_sync_profile() {
  local key value
  unset @managed@
  while IFS= read -r -d "" key; do
    if [[ "$key" == "done" ]]; then
      _dotfiles_profile=$DEVELOPER_PROFILE
      _dotfiles_pwd=$PWD
      return 0
    fi
    IFS= read -r -d "" value || break
    export "$key=$value"
  done < <("@router@" --shell-env)
  unset @managed@ _dotfiles_profile _dotfiles_pwd
  return 1
}

_dotfiles_check_profile() {
  if [[ $PWD != "${_dotfiles_pwd:-}" || "${DEVELOPER_PROFILE:-}" != "${_dotfiles_profile:-}" ]]; then
    _dotfiles_sync_profile || return 0
  fi
}

if [[ -n "${ZSH_VERSION:-}" ]]; then
  autoload -Uz add-zsh-hook
  add-zsh-hook chpwd _dotfiles_sync_profile
  add-zsh-hook precmd _dotfiles_check_profile
elif [[ -n "${BASH_VERSION:-}" ]]; then
  cd() { builtin cd "$@" && _dotfiles_sync_profile; }
  pushd() { builtin pushd "$@" && _dotfiles_sync_profile; }
  popd() { builtin popd "$@" && _dotfiles_sync_profile; }
  if [[ "${PROMPT_COMMAND[*]:-}" != *"_dotfiles_check_profile"* ]]; then
    if [[ $(declare -p PROMPT_COMMAND 2>/dev/null) == "declare -a "* ]]; then
      PROMPT_COMMAND+=(_dotfiles_check_profile)
    else
      printf -v PROMPT_COMMAND '%s\n%s' "${PROMPT_COMMAND[0]-}" _dotfiles_check_profile
    fi
  fi
fi
_dotfiles_sync_profile || :

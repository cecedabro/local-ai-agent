# The shell's settings, part of the image. Your own go in ~/.zshrc, below the line that loads this file.
autoload -Uz compinit && compinit
HISTFILE=~/.zsh_history HISTSIZE=50000 SAVEHIST=50000
setopt share_history hist_ignore_dups hist_ignore_space auto_cd interactive_comments prompt_subst
bindkey -e
bindkey '^[[A' history-search-backward
bindkey '^[[B' history-search-forward
autoload -Uz vcs_info && precmd() { vcs_info }
zstyle ':vcs_info:git:*' formats ' %F{242}%b%f'
PROMPT='%F{114}homelab%f %1~${vcs_info_msg_0_} %# '
export EDITOR=nano PATH="$HOME/.local/bin:$PATH"
alias k=kubectl ll='ls -lah --color=auto' ls='ls --color=auto'
source <(kubectl completion zsh)
# Grey text ahead of the cursor: from what you typed before, then /etc/terminal/common-commands, then what tab would fill in.
# take, right arrow or End takes all of it; ctrl + right arrow takes one word.
_zsh_autosuggest_strategy_common() {
  typeset -g suggestion=
  local line
  while IFS= read -r line; do
    [[ -n "$line" && "$line" == "${(b)1}"* ]] && { suggestion="$line"; return }
  done < /etc/terminal/common-commands
}
ZSH_AUTOSUGGEST_STRATEGY=(history common completion)
ZSH_AUTOSUGGEST_HIGHLIGHT_STYLE='fg=244'
ZSH_AUTOSUGGEST_BUFFER_MAX_SIZE=200
bindkey '^[[1;5C' forward-word
bindkey '^[[1;5D' backward-word
source /usr/share/zsh-autosuggestions/zsh-autosuggestions.zsh
source /usr/share/zsh-syntax-highlighting/zsh-syntax-highlighting.zsh
work="$(repo-status)"
[[ -n "$work" ]] && print "Not on GitHub yet:\n$work"
unset work

# PrintFarm: open the setup menu when you log in over SSH (installed as /etc/profile.d/printfarm-setup.sh).
# Turn it off in the menu ("Menu at login"), or:  touch ~/.hushprintfarm      Open it any time:  printfarm-setup
if [ -n "${SSH_TTY:-}" ] && [ -z "${PRINTFARM_MENU_SHOWN:-}" ] && [ -t 0 ] && [ -t 1 ] \
   && [ ! -e "$HOME/.hushprintfarm" ] && [ -z "${TMUX:-}${STY:-}" ] && command -v printfarm-setup >/dev/null 2>&1; then
  case $- in
    *i*) export PRINTFARM_MENU_SHOWN=1; printfarm-setup --login ;;
  esac
fi

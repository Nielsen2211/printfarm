# Spoolmill: open the setup menu when you log in over SSH (installed as /etc/profile.d/spoolmill-setup.sh).
# Turn it off in the menu ("Menu at login"), or:  touch ~/.hushspoolmill      Open it any time:  spoolmill-setup
if [ -n "${SSH_TTY:-}" ] && [ -z "${SPOOLMILL_MENU_SHOWN:-}" ] && [ -t 0 ] && [ -t 1 ] \
   && [ ! -e "$HOME/.hushspoolmill" ] && [ -z "${TMUX:-}${STY:-}" ] && command -v spoolmill-setup >/dev/null 2>&1; then
  case $- in
    *i*) export SPOOLMILL_MENU_SHOWN=1; spoolmill-setup --login ;;
  esac
fi

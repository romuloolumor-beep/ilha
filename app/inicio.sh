#!/bin/bash
# Clique no Dock: a Ilha vive dentro do Premiere, então daqui se abre o Premiere ou se instala o painel
APP="$(cd "$(dirname "$0")/../../.." && pwd)"
R="$(/usr/bin/osascript -e 'on run a' -e 'activate' -e 'return button returned of (display dialog "A Ilha fica dentro do Premiere, em Janela › Plugins UXP › Ilha." & return & return & "Na primeira vez, clique em Instalar painel e confirme no Creative Cloud." buttons {"Fechar", "Instalar painel", "Abrir o Premiere"} default button 3 cancel button 1 with title "Ilha" with icon POSIX file (item 1 of a))' -e 'end run' "$APP/Contents/Resources/Ilha.icns" 2>/dev/null)"
case "$R" in
  "Instalar painel") /usr/bin/open "$APP/Contents/Resources/Ilha - Premiere.ccx" ;;
  "Abrir o Premiere")
    P="$(ls -d /Applications/Adobe\ Premiere\ Pro*/Adobe\ Premiere\ Pro*.app 2>/dev/null | sort | tail -1)"
    if [ -n "$P" ]; then /usr/bin/open "$P"; else /usr/bin/osascript -e 'display dialog "Não achei o Premiere em Aplicativos." buttons {"OK"} default button 1 with title "Ilha"'; fi ;;
esac

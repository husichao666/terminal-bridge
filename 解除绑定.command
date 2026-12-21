#!/bin/zsh
cd "${0:A:h}" || exit 1
exec ./tbridge unbind

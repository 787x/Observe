#!/bin/sh
# This entry point is also a forced command. Never interpret the incoming text.
PATH=/usr/bin:/bin:/usr/sbin:/sbin
export PATH LC_ALL=C
case "${SSH_ORIGINAL_COMMAND:-$1}" in
 system) awk '{print int($1)}' /proc/uptime
         awk '/^processor[[:space:]]*:/{n++} END{print n+0}' /proc/cpuinfo ;;
 load) awk '{print $1,$2,$3}' /proc/loadavg ;;
 memory) awk '/^MemTotal:/{t=$2} /^MemAvailable:/{a=$2} /^SwapTotal:/{s=$2} /^SwapFree:/{f=$2} END{if(!t)exit 1;print t,a+0,s+0,f+0}' /proc/meminfo ;;
 disk) df -Pk / | awk 'END{print $2,$3,$4}' ;;
 traffic) awk -F: 'NR>2 && $1!~/^[ ]*lo$/{split($2,v," ");rx+=v[1];tx+=v[9]} END{printf "%.0f %.0f\n",rx,tx}' /proc/net/dev ;;
 *) exit 64 ;;
esac

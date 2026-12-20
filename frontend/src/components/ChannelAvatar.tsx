import { Avatar, type AvatarProps } from "@mantine/core";
import type { Channel } from "../api";

export function ChannelAvatar({ channel, ...props }: { channel: Channel } & AvatarProps) {
  return (
    <Avatar
      src={channel.has_avatar ? `/api/channels/${channel.id}/avatar` : null}
      alt={channel.name}
      name={channel.name}
      color="initials"
      {...props}
    />
  );
}

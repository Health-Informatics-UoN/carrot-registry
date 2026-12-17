"use client";

import { History, LogOut, Menu, Settings } from "lucide-react";
import Link from "next/link";
import { federatedSignOut } from "@/components/auth/auth-buttons";
import { Button } from "@/components/ui/button";
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuGroup,
  DropdownMenuItem,
  DropdownMenuLabel,
  DropdownMenuSeparator,
  DropdownMenuTrigger,
} from "@/components/ui/dropdown-menu";
import { IMPORTS_PATH } from "@/lib/registry/urls";

export function UserMenu({
  name,
  email,
  accountUrl,
}: {
  name?: string | null;
  email?: string | null;
  accountUrl: string;
}) {
  const displayName = name || email;
  if (!displayName) return null;

  return (
    <DropdownMenu>
      <DropdownMenuTrigger asChild>
        <Button
          variant="ghost"
          className="rounded-full p-1"
          aria-label="Account menu"
        >
          Hi, {displayName}
          <Menu className="size-4" />
        </Button>
      </DropdownMenuTrigger>
      <DropdownMenuContent align="end" className="w-56">
        <DropdownMenuLabel className="flex flex-col">
          <span className="truncate">{displayName}</span>
          {name && email && (
            <span className="truncate text-xs font-normal text-muted-foreground">
              {email}
            </span>
          )}
        </DropdownMenuLabel>
        <DropdownMenuSeparator />
        <DropdownMenuGroup>
          <DropdownMenuItem asChild>
            <Link href={IMPORTS_PATH}>
              <History />
              Import history
            </Link>
          </DropdownMenuItem>
          <DropdownMenuItem asChild>
            <a href={accountUrl} target="_blank" rel="noreferrer">
              <Settings />
              Manage account
            </a>
          </DropdownMenuItem>
        </DropdownMenuGroup>
        <DropdownMenuSeparator />
        <DropdownMenuItem onSelect={federatedSignOut}>
          <LogOut />
          Sign out
        </DropdownMenuItem>
      </DropdownMenuContent>
    </DropdownMenu>
  );
}

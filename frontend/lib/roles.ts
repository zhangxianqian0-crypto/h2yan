import { createContext } from "react";
import { z } from "zod";
export const Role = z.enum(["researcher", "admin", "super"]);
export type RoleName = z.infer<typeof Role>;
export const RoleContext = createContext<RoleName>("researcher");
export const roleText = {
  researcher: "研究员",
  admin: "管理员",
  super: "超级管理员",
};
export const roleHelp = {
  researcher: "上传和引用个人资料，编写自己的报告",
  admin: "另可删除、恢复和覆盖自己的资料",
  super: "另可查看团队成员和分配角色",
};

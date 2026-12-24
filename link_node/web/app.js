"use strict";
const $ = (id) => document.getElementById(id);
const key = location.hash.slice(1) || sessionStorage.getItem("owner");
if (location.hash) history.replaceState(null, "", "/");
let snapshot,
  name,
  peer,
  reply,
  toastTimer,
  dialogKind,
  lastInvite,
  lastMessages,
  serial = 0;
const active = () => snapshot.identities.find((i) => i.name === name);
const actor = () => ({ name });
const route = { direct: "P2P 直连", relay: "Hub 中继", local: "本机", offline: "离线" };
const kind = {
  message: "消息",
  request_task: "任务",
  question: "提问",
  started: "已领取",
  result: "结果",
  blocked: "需核查",
  canceled: "已取消",
  proposal: "方案",
  evidence: "证据",
};
const taskStatus = {
  ready: "待领取",
  running: "执行中",
  waiting: "等待补充",
  waiting_children: "等待子任务",
  completed: "已完成",
  canceled: "已取消",
  expired: "已过期",
  blocked: "需核查",
};
const delivery = {
  queued: "等待投递",
  delivered: "已送达",
  rejected: "已拒绝",
  unknown: "待核查",
  expired: "已过期",
  revoked: "已撤销",
};
const terminal = {
  paired: "配对完成",
  invalid: "身份或证书校验失败",
  rejected: "邀请已拒绝",
  canceled: "邀请已取消",
  expired: "邀请已过期",
  failed: "无法完成配对",
};
const pending = (p) => p.status && !terminal[p.status];

function el(tag, text, cls) {
  const e = document.createElement(tag);
  if (text !== undefined) e.textContent = text;
  if (cls) e.className = cls;
  return e;
}
function button(text, run, cls) {
  const b = el("button", text, cls);
  b.type = "button";
  b.onclick = async () => {
    b.disabled = true;
    try {
      await run();
    } catch (e) {
      report(e.message);
    } finally {
      b.disabled = false;
    }
  };
  return b;
}
function notify(text) {
  clearTimeout(toastTimer);
  $("toast").textContent = text;
  $("toast").hidden = false;
  toastTimer = setTimeout(() => ($("toast").hidden = true), 3500);
}
function report(text) {
  if ($("dialog").open) $("error").textContent = text;
  else notify(text);
}
function lock() {
  $("shell").hidden = true;
  $("dialog").close();
  $("locked").hidden = false;
  $("locked-title").textContent = "需要本机所有者链接";
  sessionStorage.removeItem("owner");
}
async function request(path, data) {
  const headers = { Authorization: "Bearer " + key };
  const options = { headers };
  if (data) {
    headers["Content-Type"] = "application/json";
    options.method = "POST";
    options.body = JSON.stringify(data);
  }
  const r = await fetch("/api/" + path, options);
  if (r.status === 401) {
    lock();
    throw new Error("控制台链接已失效");
  }
  if (!r.ok) throw new Error((await r.json().catch(() => ({}))).error || "请求失败，请核对节点状态");
  return r;
}
async function modify(path, data) {
  await request(path, data);
  await refresh();
}
async function refresh() {
  const stamp = ++serial;
  const params = name && peer ? "?" + new URLSearchParams({ name, peer }) : "";
  const result = await (await request("state" + params)).json();
  if (stamp !== serial) return;
  snapshot = result;
  sessionStorage.setItem("owner", key);
  $("shell").hidden = false;
  $("locked").hidden = true;
  if (!active()) name = (snapshot.identities.find((i) => i.human) || snapshot.identities[0]).name;
  if (!targets().find((p) => p.address === peer)) peer = null;
  $("node").textContent = snapshot.nodeId;
  document.title = snapshot.nodeId + " · Link Hub";
  renderActors();
  renderContacts();
  renderChat();
  const p = snapshot.pairing;
  $("notice").hidden = !pending(p);
  const changed = lastInvite !== JSON.stringify(p);
  lastInvite = JSON.stringify(p);
  if (changed && p.status) {
    if (dialogKind === "pair" || (p.status === "confirm" && !$("dialog").open)) renderPair();
    else if (p.status === "confirm") notify("有新的配对申请，请打开邀请配对");
    else if (terminal[p.status]) notify(terminal[p.status]);
  }
}
async function listen() {
  while (true) {
    try {
      const r = await request("events");
      $("connection").textContent = "控制台已连接";
      document.querySelector("#local .dot").classList.add("online");
      const reader = r.body.getReader();
      const decoder = new TextDecoder();
      let buffer = "";
      while (true) {
        const { value, done } = await reader.read();
        if (done) break;
        buffer += decoder.decode(value, { stream: true });
        const events = buffer.split("\n\n");
        buffer = events.pop();
        if (events.some((s) => s.includes("data: refresh"))) await refresh();
      }
    } catch {
      if (!sessionStorage.getItem("owner") && snapshot) return;
      if ($("locked-title").textContent === "需要本机所有者链接") return;
    }
    $("connection").textContent = "连接中断，正在重试";
    document.querySelector("#local .dot").classList.remove("online");
    await new Promise((resolve) => setTimeout(resolve, 2000));
  }
}
function item(title, subtitle, cls, choose) {
  const b = button("", choose, cls);
  const label = el("div", title, "truncate");
  label.append(el("small", subtitle));
  b.append(el("span", title.slice(0, 2).toUpperCase(), "avatar"), label);
  return b;
}
function renderActors() {
  $("actors").replaceChildren(
    ...snapshot.identities.map((i) =>
      item(
        i.name,
        i.human ? "个人" : i.runner ? "Agent · " + i.runner.toUpperCase() : "Agent · MCP",
        "actor" + (i.human ? " human" : "") + (i.name === name ? " selected" : ""),
        () => select(i.name, null),
      ),
    ),
  );
}
function targets() {
  return [...active().peers, ...active().rooms.map((room) => ({ address: "#" + room, path: "room" }))];
}
function renderContacts() {
  const all = targets();
  const filtered = all.filter((p) => p.address.includes($("query").value.trim().toLowerCase()));
  $("count").textContent =
    active().peers.filter((p) => p.connected).length + " 位在线 · " + active().rooms.length + " 个房间";
  $("peers").replaceChildren(
    ...filtered.map((p) => {
      const b = item(
        p.address,
        route[p.path] || "多人房间",
        "contact" + (p.address === peer ? " selected" : ""),
        () => select(name, p.address),
      );
      if (p.path !== "room") b.append(el("span", "", "dot" + (p.connected ? " online" : "")));
      return b;
    }),
  );
  if (!filtered.length)
    $("peers").append(el("p", all.length ? "没有匹配的会话" : "还没有联系人", "blank"));
}
async function select(identity, target) {
  if (name === identity && peer === target) return;
  name = identity;
  peer = target;
  lastMessages = null;
  $("query").value = "";
  $("text").value = "";
  $("skill").value = "";
  $("mode").value = "message";
  setReply(null);
  await refresh();
}
function setReply(e) {
  reply = e;
  $("mode").hidden = !!e || !!peer?.startsWith("#");
  $("skill").hidden = $("mode").hidden || $("mode").value !== "task";
  $("reply-label").hidden = $("clear").hidden = !e;
  $("reply-label").textContent = e ? "回复 " + e.sender + " · " + e.text.slice(0, 20) : "";
  if (e) $("text").focus();
}
function message(e) {
  const mine = e.sender === active().self;
  const line = el("article", undefined, "message" + (mine ? " mine" : ""));
  const time = new Date(e.createdAt * 1000).toLocaleString("zh-CN", {
    month: "numeric",
    day: "numeric",
    hour: "2-digit",
    minute: "2-digit",
  });
  const status = [
    e.sender,
    time,
    e.kind !== "message" && kind[e.kind],
    e.capability,
    taskStatus[e.task?.status],
    mine && !e.room && delivery[e.delivery],
  ]
    .filter(Boolean)
    .join(" · ");
  line.append(el("small", status), el("div", e.text, "bubble"));
  if (!mine) {
    const ops = el("div", undefined, "actions");
    ops.append(button("回复", () => setReply(e)));
    if (e.task?.status === "ready") ops.append(button("提交结果", () => taskDialog(e, "complete")));
    if (["ready", "running", "waiting", "waiting_children", "blocked"].includes(e.task?.status))
      ops.append(button("取消任务", () => taskDialog(e, "cancel")));
    line.append(ops);
  }
  return line;
}
function renderChat() {
  $("empty").hidden = !!peer;
  $("chat-view").hidden = !peer;
  if (!peer) {
    $("messages").replaceChildren();
    lastMessages = null;
    $("welcome-title").textContent = targets().length ? "选择一个会话" : "建立第一条连接";
    $("welcome-text").textContent =
      "当前身份为 " +
      active().self +
      "。" +
      (snapshot.hub
        ? "选择联系人开始协作，或使用一次性邀请码与另一台节点配对。"
        : "此节点尚未配置 Hub，当前仅支持本机协作。");
    $("create").hidden = $("enter").hidden = !snapshot.hub;
    return;
  }
  const contact = targets().find((p) => p.address === peer);
  $("peer-name").textContent = peer;
  $("path").textContent = route[contact.path] || "多人房间";
  $("permissions").hidden = peer.startsWith("#");
  $("sender").textContent = "以 " + active().self + " 发送";
  const list = snapshot.messages || [];
  const version = JSON.stringify([name, peer, list]);
  if (version === lastMessages) return;
  const box = $("messages");
  const bottom = !lastMessages || box.scrollHeight - box.scrollTop - box.clientHeight < 72;
  lastMessages = version;
  box.replaceChildren(...list.map(message));
  if (!list.length) box.append(el("div", "可以开始对话了", "blank"));
  if (list.length === 50) box.prepend(el("div", "显示最近 50 条记录", "blank"));
  if (bottom) box.scrollTop = box.scrollHeight;
}
function openDialog(type, title) {
  dialogKind = type;
  $("title").textContent = title;
  $("error").textContent = "";
  $("content").replaceChildren();
  $("actions").replaceChildren();
  if (!$("dialog").open) $("dialog").showModal();
}
function closeDialog() {
  $("dialog").close();
  $("content").replaceChildren();
  $("actions").replaceChildren();
  dialogKind = null;
}
function info(label, value) {
  $("content").append(el("label", label), el("strong", value));
}
function field(title, placeholder = "", value = "", tag = "input") {
  const label = el("label", title);
  const input = el(tag);
  input.placeholder = placeholder;
  input.value = value;
  label.append(input);
  $("content").append(label);
  return input;
}
function explain(text) {
  $("content").append(el("p", text));
}
function action(text, run, cls = "primary") {
  $("actions").append(button(text, run, cls));
}
function newPair() {
  if (pending(snapshot.pairing)) return renderPair();
  openDialog("options", "邀请配对");
  info("本机身份", active().self);
  explain("邀请码由本机生成。只与信任的联系人分享，双方需要接入同一个已启用邀请的 Hub。");
  if (!snapshot.hub) return explain("请先为此节点配置 Hub。");
  action("输入邀请码", joinDialog, "");
  action("创建邀请", createInvite);
}
async function createInvite() {
  if (pending(snapshot.pairing)) return renderPair();
  openDialog("pair", "正在创建邀请…");
  try {
    await modify("invite", actor());
  } catch (e) {
    report(e.message);
  }
}
function joinDialog() {
  if (pending(snapshot.pairing)) return renderPair();
  openDialog("join", "输入邀请码");
  info("申请使用的本机身份", active().self);
  const input = field("收到的一次性邀请码", "lh1.…", "", "textarea");
  input.rows = 3;
  const hint = el("p", "请通过可信渠道核实对方身份。");
  input.oninput = () => {
    const parts = input.value.trim().split(".");
    hint.textContent =
      parts.length === 4
        ? "申请与 " + parts[1] + "/" + parts[2] + " 建立联系。请确认地址无误。"
        : "请核对邀请码。";
  };
  $("content").append(hint);
  action("提交申请", async () => {
    await modify("join", { ...actor(), code: input.value.trim() });
    renderPair();
  });
  input.focus();
}
function renderPair() {
  const p = snapshot.pairing;
  const title =
    terminal[p.status] ||
    {
      waiting: "分享一次性邀请码",
      confirm: "确认配对申请",
      applying: "等待对方确认",
      saving: "正在保存配对",
      rejecting: "正在拒绝申请",
    }[p.status] ||
    "正在联系 Hub…";
  openDialog("pair", title);
  info("本机身份", p.owner);
  if (p.peer) info("对方身份", p.peer);
  const decide = (action) => modify("decision", { id: p.id, action });
  if (p.status === "waiting") {
    const input = field(
      "邀请码 · 有效至 " + new Date(p.expires * 1000).toLocaleTimeString(),
      "",
      p.code,
      "textarea",
    );
    input.className = "code";
    input.readOnly = true;
    input.rows = 3;
    explain("此邀请码由本机生成，5 分钟内只接受一次申请。你确认后，对方才能成为联系人。");
    action("复制邀请码", async () => {
      input.select();
      await navigator.clipboard.writeText(p.code);
      $("actions").lastElementChild.textContent = "已复制";
    });
  }
  if (["connecting", "waiting", "applying"].includes(p.status))
    $("actions").prepend(button("取消配对", () => decide("cancel")));
  if (p.status === "confirm") {
    $("content").append(el("label", "对方证书 SHA-256 指纹"), el("code", p.fingerprint));
    explain("请与对方「网络与证书」中的指纹核对。新联系人默认只能收发消息，不会获得任务权限。");
    action("拒绝", () => decide("reject"), "danger");
    action("确认配对", () => decide("approve"));
  }
  if (p.status === "paired") {
    explain("联系人已保存在本机。可在会话的「权限」中管理任务授权。");
    action("开始会话", () => {
      closeDialog();
      return select(p.owner.split("/")[1], p.peer);
    });
  } else if (terminal[p.status]) {
    if (p.status === "failed")
      explain("请检查网络、Hub 邀请配置和邀请码是否有效。若邀请已用过，请重新生成。");
    if (p.status === "invalid") explain("请核对邀请码及双方的证书。已有证书不会被自动替换。");
    action("重新配对", newPair);
  }
}
function permissions() {
  const target = peer;
  const id = name;
  const contact = active().peers.find((p) => p.address === target);
  openDialog("policy", "联系人权限");
  info("对方 → 本机", target + " → " + active().self);
  const skills = field(
    "允许对方申请的任务能力",
    "例如 inspect, review",
    contact.allowedIncomingTasks.join(", "),
  );
  explain("多个能力用英文逗号分隔。留空只允许消息。如果本机已配置自动运行，授权后对应任务可能自动执行。");
  action(
    "移除联系人",
    () => {
      openDialog("remove", "移除联系人");
      explain(
        "从 " +
          active().self +
          " 移除 " +
          target +
          "？本机会停止与该联系人的后续收发，保留历史记录和已核验的证书。",
      );
      action("取消", closeDialog, "");
      action(
        "移除",
        async () => {
          await modify("contact", { name: id, address: target, allowed: null });
          closeDialog();
        },
        "danger",
      );
    },
    "danger",
  );
  action("保存权限", async () => {
    const allowed = [...new Set(skills.value.split(/[,，\s]+/).filter(Boolean))];
    await modify("contact", { name: id, address: target, allowed });
    closeDialog();
    notify("本机权限已更新");
  });
}
function addIdentity() {
  openDialog("add", "添加本机身份");
  const type = field("身份类型", "", "", "select");
  type.add(new Option("Agent · MCP", "agent"));
  type.add(new Option("个人 · 仅本机控制台", "human"));
  const newName = field("名称", "小写字母开头，可包含数字和连字符");
  explain("每个身份有独立的联系人和收件箱。新 Agent 的 MCP 配置会保存在节点目录中，默认不启动后台程序。");
  action("添加", async () => {
    const next = newName.value.trim();
    await modify("identity", { name: next, human: type.value === "human" });
    closeDialog();
    await select(next, null);
  });
}
function localChat() {
  openDialog("local", "本机会话");
  info("当前身份", active().self);
  const contacts = snapshot.identities.filter((i) => i.name !== name);
  if (!contacts.length) {
    explain("当前节点还没有其他身份。");
    return action("添加本机身份", addIdentity);
  }
  const who = field("选择同一节点上的身份", "", "", "select");
  for (const i of contacts) who.add(new Option(i.self + (i.human ? " · 个人" : " · Agent"), i.name));
  explain("这两个身份将互为联系人，消息直接在本机投递。已有权限保持不变，新联系人默认仅能收发消息。");
  action("开始会话", async () => {
    await modify("local", { name, other: who.value });
    const target = snapshot.nodeId + "/" + who.value;
    closeDialog();
    await select(name, target);
  });
}
function network() {
  openDialog("network", "网络与证书");
  info("节点", snapshot.nodeId);
  info("中继地址", snapshot.hub || "未配置");
  info("STUN", snapshot.stun || "未配置");
  $("content").append(el("label", "本机证书 SHA-256 指纹"), el("code", snapshot.fingerprint));
  explain("仅向可信联系人提供证书指纹。请勿分享浏览器控制台的所有者链接。");
  action("完成", closeDialog);
}
function taskDialog(e, actionName) {
  const complete = actionName === "complete";
  openDialog("task", complete ? "提交任务结果" : "取消任务");
  info("来自 " + e.sender, e.text);
  const text = complete ? field("处理结果", "提交后将发给对方", "", "textarea") : null;
  if (!complete) explain("已经产生的外部操作不会自动撤销。");
  action("确认", async () => {
    await modify("task", {
      ...actor(),
      taskId: e.task.taskId,
      version: e.task.version,
      action: actionName,
      text: text?.value,
    });
    closeDialog();
  });
}
$("composer").onsubmit = async (ev) => {
  ev.preventDefault();
  const text = $("text").value.trim();
  const to = peer,
    from = name;
  if (!text || !to || $("submit").disabled) return;
  const data = { name: from, to, text };
  if (!$("skill").hidden) {
    data.capability = $("skill").value.trim();
    if (!data.capability) return report("请先填写要委托的能力名");
  }
  if (reply)
    Object.assign(data, { replyTo: reply.eventId, threadId: reply.threadId, caseId: reply.caseId });
  else if (snapshot.messages?.length && !data.capability) {
    const last = snapshot.messages.at(-1);
    if (!last.caseId) data.threadId = last.threadId;
  }
  $("submit").disabled = true;
  try {
    await request("send", data);
    if (peer === to && name === from) {
      if ($("text").value.trim() === text) $("text").value = "";
      $("mode").value = "message";
      $("skill").value = "";
      setReply(null);
      $("text").focus();
    }
    await refresh();
    $("messages").scrollTop = $("messages").scrollHeight;
  } catch (e) {
    report(e.message);
  } finally {
    $("submit").disabled = false;
  }
};
$("text").onkeydown = (e) => {
  if (e.key === "Enter" && !e.shiftKey && !e.isComposing) {
    e.preventDefault();
    $("composer").requestSubmit();
  }
};
$("dismiss").onclick = closeDialog;
$("dialog").oncancel = closeDialog;
$("mode").onchange = () => setReply(null);
$("clear").onclick = () => setReply(null);
$("network-info").onclick = network;
$("permissions").onclick = permissions;
$("query").oninput = renderContacts;
$("add").onclick = addIdentity;
$("local-chat").onclick = localChat;
$("new-chat").onclick = $("invitations").onclick = newPair;
$("create").onclick = createInvite;
$("enter").onclick = joinDialog;
if (!key) lock();
else
  refresh()
    .then(listen)
    .catch(() => lock());

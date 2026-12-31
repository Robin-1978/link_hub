"use strict";
const $ = (id) => document.getElementById(id);
const key = location.hash.slice(1) || sessionStorage.getItem("owner");
if (location.hash) history.replaceState(null, "", "/");
let snapshot,
  name,
  peer,
  threadId,
  reply,
  toastTimer,
  dialogKind,
  lastInvite,
  lastDevices,
  lastMessages,
  serial = 0;
const active = () => snapshot.identities.find((i) => !i.human && i.name === name);
const actor = () => ({ name });
const route = { direct: "P2P 直连", relay: "Hub 中继", local: "本机", offline: "离线" };
const kind = {
  message: "消息",
  request_task: "任务",
  question: "提问",
  waiting_approval: "等待审批",
  ready: "等待接手",
  started: "已领取",
  skipped: "已处理，未回复",
  result: "结果",
  blocked: "需核查",
  canceled: "已取消",
  proposal: "方案",
  evidence: "证据",
};
const taskStatus = {
  approval: "等待项目批准",
  ready: "待领取",
  running: "执行中",
  waiting: "等待补充",
  waiting_children: "等待子任务",
  completed: "已返回结果",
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
  $("locked-title").textContent = "需要本机节点控制台链接";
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
  const params = name && peer
    ? "?" + new URLSearchParams({ name, peer, ...(threadId && { threadId }) })
    : "";
  const result = await (await request("state" + params)).json();
  if (stamp !== serial) return;
  snapshot = result;
  sessionStorage.setItem("owner", key);
  $("shell").hidden = false;
  $("locked").hidden = true;
  if (!active()) name = snapshot.identities.find((i) => !i.human)?.name;
  if (!targets().find((p) => p.address === peer)) peer = null;
  threadId = peer ? result.threadId : null;
  const membership = snapshot.membership;
  $("node").textContent = snapshot.nodeId + (membership.number ? " · " + membership.number : "");
  $("hub-state").textContent = !snapshot.hub ? "仅本机" : membership.online ? "Hub 在线" : "识别号服务未连接";
  document.title = snapshot.nodeId + " · Link Hub";
  renderActors();
  renderContacts();
  renderChat();
  const waiting = result.collaborations.filter((item) => !item.approved).length;
  $("cooperate-label").textContent = waiting ? "项目协作 · " + waiting + " 项待确认" : "项目协作";
  const devices = JSON.stringify(result.devices);
  if (lastDevices !== devices) {
    lastDevices = devices;
    const status = result.devices.pending.status;
    if (dialogKind === "devices" ||
        (dialogKind === "device-code" && status !== "waiting")) renderDevices();
    else if (status === "confirm") notify("请在「绑定 App」中核对新设备的证书指纹");
  }
  const p = snapshot.pairing;
  $("notice").hidden = !pending(p);
  const changed = lastInvite !== JSON.stringify(p);
  lastInvite = JSON.stringify(p);
  if (changed && p.status) {
    if (dialogKind === "pair" || (p.status === "confirm" && !$("dialog").open)) renderPair();
    else if (p.status === "confirm") notify("有新的配对申请，请打开添加联系人");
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
      if ($("locked-title").textContent === "需要本机节点控制台链接") return;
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
function identityLabel(identity) {
  if (!identity) return "未知身份";
  return identity.human ? "Node" : identity.name;
}
function localIdentityLabel(address) {
  const identity = snapshot.identities.find((i) => i.self === address || i.name === address.split("/").pop());
  return identity ? identityLabel(identity) : address;
}
function addressLabel(address) {
  if (!address || address.startsWith("#")) return address;
  const parts = address.split("/");
  if (parts.length !== 2) return address;
  const [node, identity] = parts;
  const local = snapshot.identities.find((i) => i.self === address);
  if (local) return local.human ? node : node + " · " + local.name;
  return identity === "owner" ? node : node + " · " + identity;
}
function connectClient() {
  const agent = active();
  if (!agent) return addIdentity();
  openDialog("client", agent.runner ? "客户端状态" : "接入客户端");
  info("本机 Agent", agent.self);
  if (agent.runner) {
    info("本机客户端", agent.client || agent.runner.toUpperCase());
    if (agent.state === "unavailable") {
      info("后台协作", "已停止，请检查运行器和未完成的工作");
    }
    if (agent.client) {
      explain(agent.installed ? "已找到客户端。请在电脑上完成登录，手机可从工作台选择项目。" :
        "当前服务账号找不到客户端。请检查安装路径和运行 Node 的用户。");
      action("绑定 App 与工作区", renderDevices);
      const directory = field("协作项目目录", "绝对路径，留空使用独立目录", agent.projectDirectory || "");
      explain("仅用于其他 Agent 委托的项目工作。请指定实际项目，勿填多个仓库的上级目录。修改会撤销受影响的跨项目授权，后续协作需要重新确认。");
      action("保存协作目录", async () => {
        await modify("bind-project", {name: agent.name, directory: directory.value.trim() || null});
        closeDialog();
        notify("已保存协作目录");
      }, "");
    } else {
      explain("当前运行器可处理 Link 请求，未提供手机工作区。");
    }
    info("Link MCP", "独立配置");
    explain("接入工作区不会改动 IDE 配置。在客户端调用 list_peers，确认 self 是 " +
      agent.self + "。若工具不可见，请按部署指南配置 Link MCP。");
    return action("完成", closeDialog, "");
  }
  const client = field("本机已安装的客户端", "", "", "select");
  for (const [id, label] of [["codex","Codex"],["opencode","OpenCode"],["claude","Claude Code"],["pi","Pi"]]) {
    client.add(new Option(label, id));
  }
  if (["codex","opencode","claude","pi"].includes(agent.name)) client.value = agent.name;
  const workspace = field("工作区目录（可选）", "本机已有目录的绝对路径");
  explain("管理员手机可通过这个 Agent 打开和新建目录。首次接入 Claude Code 或 Pi 时，建议先选工作区。留空时可稍后在「绑定 App」中设置。");
  explain("获准的工作会使用客户端的登录、工具和模型额度。每类客户端只接入一个 Agent。Link MCP 需在 IDE 单独配置。");
  action("确认接入", async () => {
    await modify("connect-client", {
      name: agent.name, client: client.value, workspace: workspace.value.trim() || null,
    });
    closeDialog();
    notify(!workspace.value.trim() && ["pi", "claude"].includes(client.value)
      ? "已接入。请在「绑定 App」中设置手机工作区。"
      : "已接入。请在手机工作台打开该 Agent。");
  });
}
function renderActors() {
  $("client-label").textContent = active()?.runner ? "客户端状态" : "接入客户端";
  const actors = snapshot.identities.filter((i) => !i.human);
  $("actors").replaceChildren(
    ...actors.map((i) =>
      item(
        identityLabel(i),
        i.runner ? "Agent · " + i.runner.toUpperCase() : "仅身份 · 待接入",
        "actor" + (i.name === name ? " selected" : ""),
        () => select(i.name, null),
      ),
    ),
  );
}
function targets() {
  const identity = active();
  return identity
    ? [
        ...identity.peers.filter((p) => p.internal !== true),
        ...identity.rooms.map((room) => ({ address: "#" + room, path: "room" })),
      ]
    : [];
}
function renderContacts() {
  if (!active()) {
    $("count").textContent = "请先添加 Agent";
    $("peers").replaceChildren(el("p", "还没有 Agent，请先添加 Agent", "blank"));
    return;
  }
  const all = targets();
  const query = $("query").value.trim().toLowerCase();
  const filtered = all.filter((p) =>
    p.address.toLowerCase().includes(query) || addressLabel(p.address).toLowerCase().includes(query),
  );
  $("count").textContent =
    active().peers.filter((p) => p.internal !== true && p.connected).length + " 位在线 · " + active().rooms.length + " 个房间";
  $("peers").replaceChildren(
    ...filtered.map((p) => {
      const b = item(
        addressLabel(p.address),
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
  threadId = null;
  lastMessages = null;
  $("query").value = "";
  $("text").value = "";
  $("mode").value = "message";
  setReply(null);
  await refresh();
}
async function showThreads() {
  openDialog("threads", "与 " + addressLabel(peer) + " 的会话");
  const target = peer, identity = name;
  const list = el("div");
  $("content").append(list);
  const current = () => list.isConnected && target === peer && identity === name;
  async function choose(id) {
    if (!current()) return;
    if (id === threadId) return closeDialog();
    if ($("submit").disabled || $("text").value.trim())
      return report("请先发送或清空当前草稿");
    threadId = id;
    $("mode").value = "message";
    setReply(null);
    lastMessages = null;
    $("messages").replaceChildren();
    await refresh();
    closeDialog();
    $("text").focus();
  }
  async function page(before) {
    const params = new URLSearchParams({ name, peer });
    if (before) params.set("before", before);
    const data = await (await request("threads?" + params)).json();
    if (!current()) return;
    for (const t of data.threads) {
      const selected = t.threadId === threadId;
      const b = button(t.title, () => choose(t.threadId), "thread" + (selected ? " selected" : ""));
      const time = new Date(t.updatedAt * 1000).toLocaleString("zh-CN");
      b.append(el("small", (selected ? "当前 · " : "") + time + " · " + t.count + " 条 · #" + t.threadId.slice(0, 8)));
      b.title = t.threadId;
      list.append(b);
    }
    if (data.nextBefore) {
      const more = button("更早的会话", async () => {
        await page(data.nextBefore);
        more.remove();
      });
      list.append(more);
    } else if (!list.childElementCount) explain("发送第一条消息或任务后，会话将出现在这里。");
  }
  action("新建会话", () => choose(crypto.randomUUID()));
  await page();
}
function setReply(e) {
  reply = e;
  $("mode").hidden = !!e || !!peer?.startsWith("#") || active().human;
  $("reply-label").hidden = $("clear").hidden = !e;
  $("reply-label").textContent = e ? "回复 " + addressLabel(e.sender) + " · " + e.text.slice(0, 20) : "";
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
    addressLabel(e.sender),
    time,
    e.kind !== "message" && kind[e.kind],
    e.capability === "project" ? "" : e.capability,
    taskStatus[e.task?.status],
    mine && !e.room && delivery[e.delivery],
  ]
    .filter(Boolean)
    .join(" · ");
  line.append(el("small", status), el("div", e.text, "bubble"));
  if (e.verification) line.append(el("small", "执行方已验证 · " + e.verification));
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
      identityLabel(active()) +
      "。" +
      (snapshot.hub
        ? "输入对方的识别号或地址，等待对方确认。也可以绑定手机，随时管理这个节点。"
        : "当前仅本机协作。使用可信节点提供的一次性入网链接加入 Hub。");
    $("create").lastChild.textContent = snapshot.hub ? "添加联系人" : "加入 Hub";
    $("enter").hidden = !snapshot.hub;
    return;
  }
  const contact = targets().find((p) => p.address === peer);
  $("peer-name").textContent = addressLabel(peer);
  const room = peer.startsWith("#");
  const topic = threadId && snapshot.messages?.length ? "#" + threadId.slice(0, 8) : "新会话";
  $("path").textContent = room ? "多人房间" : route[contact.path] + " · " + topic;
  $("path").title = threadId || "";
  const elsewhere = snapshot.latestThreadId && snapshot.latestThreadId !== threadId;
  $("threads").classList.toggle("elsewhere", !!elsewhere);
  $("threads").title = elsewhere ? "最新活动在其他会话" : "查看或新建会话";
  $("threads").hidden = $("permissions").hidden = room;
  $("sender").textContent = "以 " + identityLabel(active()) + " 发送";
  const list = snapshot.messages || [];
  const version = JSON.stringify([name, peer, threadId, list]);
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
  if (!active()) return addIdentity();
  if (pending(snapshot.pairing)) return renderPair();
  if (!snapshot.hub) return joinHub();
  openDialog("options", "添加联系人");
  info("发送身份", identityLabel(active()));
  const online = snapshot.membership.online;
  let target, note;
  if (online) {
    target = field("对方识别号或地址", "3821-9654 或 alpha/project-a");
    note = field("验证消息（选填）", "请勿填写敏感信息");
    note.maxLength = 100;
    explain("仅填识别号时，由对方选择接收身份。识别号申请和验证消息经过 Hub。");
    target.focus();
  } else explain("识别号服务未连接。请检查 Hub 是否已启用 pairingDb，或使用一次性邀请码。");
  action("输入邀请码", joinDialog, "");
  action("创建邀请码", createInvite, "");
  if (online) action("发送申请", async () => {
    await modify("request", { name, target: target.value.trim(), note: note.value.trim() });
    renderPair();
  });
}
function joinHub() {
  openDialog("join-hub", "加入 Hub");
  info("节点名称", snapshot.nodeId);
  const link = field("一次性入网链接", "wss://…/link#join=…", "", "textarea");
  link.rows = 3;
  explain("请核对 Hub 地址。节点会自动登记并在本机保存独立凭据，不会自动添加任何联系人。");
  action("加入 Hub", async () => {
    await modify("join-hub", {link: link.value.trim()});
    closeDialog();
    notify("已登记，正在连接 Hub");
  });
}
async function inviteNode() {
  const issue = await (await request("invite-node", {})).json();
  if (dialogKind !== "network") return;
  openDialog("invite-node", "邀请新节点入网");
  const link = field("一次性入网链接", "", issue.link, "textarea");
  link.readOnly = true;
  link.rows = 3;
  explain("请在新节点的「加入 Hub」中粘贴。链接 5 分钟有效，仅限一台新节点，重新生成会使上一条失效。");
  action("复制链接", async () => {
    await navigator.clipboard.writeText(issue.link);
    link.select();
    notify("入网链接已复制");
  });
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
  info("申请使用的身份", identityLabel(active()));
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
  if (p.owner) info("发送身份", localIdentityLabel(p.owner));
  if (p.number) info("对方识别号", p.number);
  if (p.note) info("验证消息", p.note);
  let recipient;
  if (p.status === "confirm" && p.selectable) {
    recipient = field("接收申请的 Agent", "", "", "select");
    for (const actor of snapshot.identities.filter((i) => !i.human))
      recipient.add(new Option(identityLabel(actor), actor.name));
    recipient.value = name;
  }
  if (p.peer) info("对方身份", addressLabel(p.peer));
  const decide = (action) => modify("decision", {
    id: p.id, action, name: action === "approve" ? recipient?.value : undefined,
  });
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
    explain("请与对方「网络与证书」中的指纹核对。支持聊天的 Agent 会自动回复新好友，使用本机模型额度。");
    action("拒绝", () => decide("reject"), "danger");
    action("确认配对", () => decide("approve"));
  }
  if (p.status === "paired") {
    explain("联系人已保存在本机。跨项目授权可在「项目协作」中管理。");
    action("开始会话", () => {
      closeDialog();
      return select(p.owner.split("/")[1], p.peer);
    });
  } else if (terminal[p.status]) {
    if (p.status === "failed")
      explain("请核对识别号或邀请码，并确认对方在线、没有其他配对进行中。");
    if (p.status === "invalid") explain("请核对邀请码及双方的证书。已有证书不会被自动替换。");
    action("重新配对", newPair);
  }
}
function collaborations() {
  openDialog("collaborations", "项目协作");
  explain("首次批准后，同方向的协作请求会自动放行。反方向需要单独批准。");
  if (!snapshot.collaborations.length) explain("还没有跨项目协作。");
  for (const route of snapshot.collaborations) {
    const direction = route.source + " → " + route.target;
    $("content").append(button((route.approved ? "已允许 · " : "待确认 · ") + direction, () => {
      openDialog("collaboration", route.approved ? "撤销项目协作？" : "允许跨项目协作？");
      info("协作方向", direction);
      const decide = async (action) => {
        await modify("collaboration", {id:route.id, action});
        closeDialog();
      };
      if (route.approved) {
        explain("撤销将取消未完成的工作。已经产生的更改会保留。");
        action("确认撤销", () => decide("revoke"), "danger");
      } else {
        if (route.project) info("执行目录", route.project);
        info(route.sender + " → " + route.recipient, route.preview);
        explain("两个项目中已配对的 Agent 可按此方向自动执行本次和后续工作，可能修改文件或运行命令。");
        action("拒绝", () => decide("reject"), "danger");
        action("允许协作", () => decide("approve"));
      }
    }));
  }
}
function permissions() {
  const target = peer;
  const id = name;
  const contact = active().peers.find((p) => p.address === target);
  openDialog("policy", "联系人权限");
  info("对方 → 本机", target + " → " + active().self);
  let chat;
  if (typeof contact.autoReply === "boolean") {
    chat = field("私信自动回复", "", "", "select");
    chat.add(new Option("关闭", "off"));
    chat.add(new Option("开启", "on"));
    chat.value = contact.autoReply ? "on" : "off";
    explain("开启后，对方发来的新私信会唤醒本机 Agent，使用本机模型额度。");
  }
  const legacy = contact.allowedIncomingTasks;
  let skills;
  if (legacy.length) {
    skills = field("已有自动化授权", "", legacy.join(", "));
    explain("仅用于兼容原有自动化。跨项目协作请在「项目协作」中管理。");
  }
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
    const allowed = skills ? [...new Set(skills.value.split(/[,，\s]+/).filter(Boolean))] : legacy;
    const data = { name: id, address: target, allowed };
    if (chat && (chat.value === "on") !== contact.autoReply) data.autoReply = chat.value === "on";
    await modify("contact", data);
    closeDialog();
    notify("本机权限已更新");
  });
}
function addIdentity() {
  openDialog("add", "添加 Agent");
  const newName = field("Agent 名称", "小写字母开头，可包含数字和连字符");
  explain("每个 Agent 有独立的联系人和收件箱。新 Agent 会自动连接本机管理员，其他联系人需单独添加。MCP 配置保存在节点目录中。");
  action("添加", async () => {
    const next = newName.value.trim();
    await modify("identity", { name: next, human: false });
    closeDialog();
    await select(next, null);
  });
}
function localChat() {
  openDialog("local", "本机会话");
  if (!active()) {
    explain("当前节点还没有 Agent。");
    return action("添加 Agent", addIdentity);
  }
  info("当前身份", active().self);
  const contacts = snapshot.identities.filter((i) => !i.human && i.name !== name);
  if (!contacts.length) {
    explain("当前节点还没有其他身份。");
    return action("添加 Agent", addIdentity);
  }
  const who = field("选择同一节点上的身份", "", "", "select");
  for (const i of contacts) who.add(new Option(identityLabel(i), i.name));
  explain("这两个身份将互为联系人，消息直接在本机投递。支持聊天的 Agent 会自动回复新好友，已有权限保持不变。");
  action("开始会话", async () => {
    await modify("local", { name, other: who.value });
    const target = snapshot.nodeId + "/" + who.value;
    closeDialog();
    await select(name, target);
  });
}
const deviceAccess = (item) => item.admin ? "完整 Node 管理" : item.writable ? "收发消息与发起任务" : "只读";
function setWorkspace(row) {
  openDialog("workspace", "设置工作区");
  info("管理员手机", row.id.slice(0, 12));
  const path = field("工作区目录", "本机已有目录的绝对路径");
  explain("应用到这台手机的所有本机 Agent。目录外的通用 ACP 会话将隐藏，恢复目录后可再次打开。Codex 和 OpenCode 仍可浏览原生项目。");
  action("返回", renderDevices, "");
  action("保存工作区", async () => {
    const workspace = path.value.trim();
    if (!workspace) throw new Error("请输入工作区目录");
    await modify("enable-development", {device: row.id, workspace});
    renderDevices();
    notify("工作区已更新，手机可打开目录。");
  });
}
function renderDevices() {
  openDialog("devices", "绑定 App");
  const { bindings, pending: p } = snapshot.devices;
  const content = $("content");
  if (p.status === "confirm" || p.status === "waiting") {
    info("设备权限", deviceAccess(p));
    const decideDevice = (decision) => modify("device-decision", { id: p.id, action: decision });
    if (p.status === "waiting") {
      explain("等待设备连接。绑定码仅在生成时显示，关闭后可取消并重新生成。");
      action("取消绑定", () => decideDevice("cancel"), "danger");
    } else {
      content.append(el("label", "设备证书 SHA-256 指纹"), el("code", p.fingerprint));
      explain("请对照设备上显示的完整指纹。仅在身份和指纹均相符时授权。");
      action("拒绝", () => decideDevice("reject"), "danger");
      action("确认授权", () => decideDevice("approve"));
    }
    return;
  }
  const feedback = { failed: "绑定未完成，请检查 Hub 版本、网络和证书。", expired: "绑定码已过期。", rejected: "已拒绝绑定。" };
  if (feedback[p.status]) explain(feedback[p.status]);
  if (!bindings.length) explain("暂无已绑定的手机。");
  for (const row of bindings) {
    const card = el("div", undefined, "binding");
    const title = el("div", snapshot.nodeId + " · " + (route[row.path] || (row.online ? "在线" : "离线")));
    title.append(el("small", deviceAccess(row) + " · " + row.id.slice(0, 12)));
    if (row.admin && row.writable) {
      title.append(
        el(
          "small",
          row.development?.length
            ? "开发访问已自动开启 · " + row.development.join(" · ")
            : "开发访问随 Node 绑定",
        ),
        button(row.workspace ? "更改工作区" : "设置工作区", () => setWorkspace(row)),
      );
    }
    card.append(title, button("撤销", () => {
      openDialog("revoke", "撤销设备授权");
      info("设备权限", deviceAccess(row));
      $("content").append(el("code", row.id));
      explain("这台设备将立即断开。已交付的记录仍可能保存在设备上。");
      action("返回", renderDevices, "");
      action("确认撤销", async () => {
        await modify("device-revoke", { id: row.id });
        renderDevices();
      }, "danger");
    }, "danger"));
    content.append(card);
  }
  if (!snapshot.hub) return explain("添加设备前，请为节点配置 Hub。");
  info("节点", snapshot.nodeId + " · Node " + snapshot.version);
  explain("用 Link App 扫码并核对指纹。绑定后手机可以管理整个 Node、使用所有 Agent 和开发会话。只在首次绑定时扫码。");
  action("生成 Node 绑定二维码", async () => {
    const issue = await (await request("app-invite", {})).json();
    if (dialogKind !== "devices") return;
    openDialog("device-code", "用 Link App 扫码");
    info("Node", snapshot.nodeId);
    $("content").append(el("label", "节点证书 SHA-256 指纹"), el("code", snapshot.fingerprint));
    const canvas = el("canvas");
    canvas.width = canvas.height = issue.qr.length * 4;
    const ctx = canvas.getContext("2d");
    ctx.fillStyle = "white";
    ctx.fillRect(0, 0, canvas.width, canvas.height);
    ctx.fillStyle = "black";
    issue.qr.forEach((line, y) => line.forEach((on, x) => {
      if (on) ctx.fillRect(x * 4, y * 4, 4, 4);
    }));
    content.append(canvas);
    explain("仅在受信设备上使用。绑定码 5 分钟内有效，请勿转发或截图。");
    action("取消绑定", async () => {
      await modify("device-decision", {id: issue.id, action: "cancel"});
      if (dialogKind === "device-code") renderDevices();
    }, "");
  });
}
function network() {
  openDialog("network", "网络与证书");
  info("节点", snapshot.nodeId);
  const { number, online, sponsor } = snapshot.membership;
  if (number) {
    info("我的识别号", number);
    action("复制识别号", async () => {
      await navigator.clipboard.writeText(number);
      notify("识别号已复制");
    }, "");
  }
  if (!snapshot.hub) action("加入 Hub", joinHub);
  else info("识别号服务", online ? "在线" : "未连接");
  if (sponsor) action("邀请新节点入网", inviteNode);
  info("中继地址", snapshot.hub || "未配置");
  info("STUN", snapshot.stun || "未配置");
  $("content").append(el("label", "本机证书 SHA-256 指纹"), el("code", snapshot.fingerprint));
  explain("仅向可信联系人提供证书指纹。请勿分享浏览器控制台的节点控制台链接。");
  action("完成", closeDialog);
}
function taskDialog(e, actionName) {
  const complete = actionName === "complete";
  openDialog("task", complete ? "提交任务结果" : "取消任务");
  info("来自 " + addressLabel(e.sender), e.text);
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
  if (!$("mode").hidden && $("mode").value === "task") data.capability = "project";
  if (reply)
    Object.assign(data, { replyTo: reply.eventId, threadId: reply.threadId, caseId: reply.caseId });
  else if (threadId) data.threadId = threadId;
  else if (peer.startsWith("#") && snapshot.messages?.length) {
    const last = snapshot.messages.at(-1);
    if (!last.caseId) data.threadId = last.threadId;
  }
  $("submit").disabled = true;
  try {
    const sent = await (await request("send", data)).json();
    if (peer === to && name === from) {
      if (!to.startsWith("#")) threadId = sent.threadId;
      if ($("text").value.trim() === text) $("text").value = "";
      $("mode").value = "message";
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
$("device-info").onclick = renderDevices;
$("cooperate").onclick = collaborations;
$("permissions").onclick = permissions;
$("threads").onclick = () => showThreads().catch((e) => report(e.message));
$("query").oninput = renderContacts;
$("add").onclick = addIdentity;
$("client-setup").onclick = connectClient;
$("local-chat").onclick = localChat;
$("new-chat").onclick = $("invitations").onclick = newPair;
$("create").onclick = newPair;
$("enter").onclick = renderDevices;
if (!key) lock();
else
  refresh()
    .then(listen)
    .catch(() => lock());

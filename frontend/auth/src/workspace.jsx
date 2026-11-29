import React, { useCallback, useEffect, useLayoutEffect, useRef, useState } from "react";
import {
  motion,
  LayoutGroup,
  AnimatePresence,
  useReducedMotion,
  useSpring,
  useAnimationControls,
} from "framer-motion";
import {
  Copy, Pencil, RotateCcw, LoaderCircle,
  AudioLines,
  ArrowUp,
  ArrowUpRight,
  Check,
  ChevronDown,
  Download,
  FileAudio,
  FileText,
  Headphones,
  LogOut,
  PanelLeftClose,
  PanelLeftOpen,
  Mic,
  Moon,
  MoreHorizontal,
  Pin,
  Plus,
  Search,
  Square,
  Sun,
  Trash2,
  CloudUpload,
  X,
  Video,
} from "lucide-react";
import Markdown from "react-markdown";
import remarkGfm from "remark-gfm";
import "./workspace.css";
import AmbientDotsBackground from "./AmbientDotsBackground.jsx";
import { api, waitForJob, streamChat } from "./api.js";
import { entranceVariants, tabSpring } from "./workspace-motion.js";

const pointerEffects = window.matchMedia(
  "(hover: hover) and (pointer: fine) and (prefers-reduced-motion: no-preference)",
);

function canIlluminate(event) {
  return event.pointerType !== "touch" &&
    pointerEffects.matches;
}

function moveSpotlight(event) {
  if (!canIlluminate(event)) return;
  const panel = event.currentTarget;
  const bounds = panel.getBoundingClientRect();
  panel.style.setProperty("--spot-x", `${event.clientX - bounds.left}px`);
  panel.style.setProperty("--spot-y", `${event.clientY - bounds.top}px`);
  if (!panel.hasAttribute("data-illuminated")) panel.setAttribute("data-illuminated", "");
}

function clearSpotlight(event) {
  event.currentTarget.removeAttribute("data-illuminated");
}

const spotlightEvents = {
  onPointerMove: moveSpotlight,
  onPointerLeave: clearSpotlight,
  onPointerCancel: clearSpotlight,
};

function TactileButton(props) {
  const spring = { stiffness: 270, damping: 34 };
  const rotateX = useSpring(0, spring);
  const rotateY = useSpring(0, spring);
  const reduced = useReducedMotion();
  function tilt(event) {
    if (!canIlluminate(event) || event.currentTarget.disabled) return;
    const rect = event.currentTarget.getBoundingClientRect();
    const angle = fraction => Math.max(-2, Math.min(2, (fraction - 0.5) * 4));
    rotateX.set(-angle((event.clientY - rect.top) / rect.height));
    rotateY.set(angle((event.clientX - rect.left) / rect.width));
  }
  function settle() {
    rotateX.set(0);
    rotateY.set(0);
  }
  return <motion.button {...props} data-tactile="" onPointerMove={tilt}
    onPointerLeave={settle} onPointerCancel={settle} onBlur={settle}
    style={reduced ? undefined : { transformPerspective: 1000, rotateX, rotateY }} />;
}

function download(text, filename) {
  const url = URL.createObjectURL(
    new Blob([text], { type: "text/plain;charset=utf-8" }),
  );
  const anchor = document.createElement("a");
  anchor.href = url;
  anchor.download = filename;
  anchor.click();
  setTimeout(() => URL.revokeObjectURL(url), 1000);
}
function Mark() {
  return (
    <span className="brand-mark">
      <AudioLines size={27} strokeWidth={2.4} />
    </span>
  );
}
function Tabs({ items, value, onChange, label }) {
  const reduced = useReducedMotion();
  return (
    <LayoutGroup id={label}>
      <div className="segment" role="tablist" aria-label={label}>
        {items.map((item, index) => (
          <button
            type="button"
            key={item.id}
            id={`${label}-${item.id}`}
            role="tab"
            aria-selected={value === item.id}
            tabIndex={value === item.id ? 0 : -1}
            onKeyDown={(event) => {
              if (
                ["ArrowRight", "ArrowLeft", "Home", "End"].includes(event.key)
              ) {
                event.preventDefault();
                const next =
                  event.key === "Home"
                    ? 0
                    : event.key === "End"
                      ? items.length - 1
                      : (index +
                          (event.key === "ArrowRight" ? 1 : -1) +
                          items.length) %
                        items.length;
                onChange(items[next].id);
                event.currentTarget.parentElement.children[next].focus();
              }
            }}
            onClick={() => onChange(item.id)}
          >
            {value === item.id && (
              <motion.span
                className="active-pill"
                layoutId="active-tab"
                transition={reduced ? { duration: 0 } : tabSpring}
              />
            )}
            <span>
              {item.icon}
              {item.label}
            </span>
          </button>
        ))}
      </div>
    </LayoutGroup>
  );
}
function SessionTitleEditor({ session, save, close }) {
  const [draft, setDraft] = useState(session.title);
  const [error, setError] = useState("");
  const [saving, setSaving] = useState(false);
  const input = useRef(null);
  const settled = useRef(false);
  useLayoutEffect(() => {
    input.current.focus();
    input.current.select();
  }, []);

  function finish() {
    const row = input.current?.closest(".session-row");
    const restoreFocus = row?.contains(document.activeElement);
    close();
    if (restoreFocus) requestAnimationFrame(() => row.querySelector(".session-select")?.focus());
  }

  async function commit() {
    if (settled.current) return;
    const title = draft.trim();
    if (!title) {
      setError("Enter a session title.");
      return;
    }
    settled.current = true;
    if (title === session.title) { finish(); return; }
    setSaving(true);
    try {
      await save(title);
      finish();
    } catch (err) {
      settled.current = false;
      setSaving(false);
      setError(err.message);
    }
  }

  return <div className="session-title-editor"
    onBlur={e => { if (!e.currentTarget.contains(e.relatedTarget)) commit(); }}
    onKeyDown={e => {
      if (e.nativeEvent.isComposing) return;
      if (e.key === "Escape") {
        e.preventDefault();
        e.stopPropagation();
        if (!settled.current) { settled.current = true; finish(); }
      } else if (e.key === "Enter") { e.preventDefault(); commit(); }
    }}>
    <input ref={input} value={draft} maxLength={200} readOnly={saving}
      aria-label="Session title" aria-invalid={Boolean(error)}
      aria-describedby={error ? "session-title-error" : undefined}
      onChange={e => { setDraft(e.target.value); setError(""); }}/>
    <button type="button" className="icon-button" aria-label="Save session title" title="Save session title"
      aria-disabled={saving} onClick={commit}><Check size={16}/></button>
    {error && <small role="alert" id="session-title-error">{error}</small>}
  </div>;
}

export default function Workspace({ userId, onSignOut, username = "Admin" }) {
  const [dark, setDark] = useState(
    () => localStorage.getItem("echomind-preview-theme") === "dark",
  );
  const [sessions, setSessions] = useState([]);
  const [active, setActive] = useState(null);
  const [search, setSearch] = useState("");
  const [renameId, setRenameId] = useState(null);
  const [menu, setMenu] = useState(null);
  const [sidebar, setSidebar] = useState(false);
  const [collapsed, setCollapsed] = useState(() => {
    try { return localStorage.getItem("echomind-sidebar-collapsed") === "true"; }
    catch { return false; }
  });
  const [mobile, setMobile] = useState(
    () => matchMedia("(max-width: 1000px)").matches,
  );
  const reduced = useReducedMotion();
  const entranceControls = useAnimationControls();
  const firstMount = useRef(true);
  useEffect(() => {
    firstMount.current = false;
    if (reduced) entranceControls.set("visible");
    else entranceControls.start("visible");
    return () => entranceControls.stop();
  }, [entranceControls, reduced]);
  const entrance = (delay = 0, x = 0, y = 0, enabled = true) => ({
    variants: entranceVariants,
    custom: { delay, x, y, instant: !!reduced || !enabled },
    initial: firstMount.current && !reduced && enabled ? "hidden" : "visible",
    animate: entranceControls,
  });
  const [notice, setNotice] = useState("");
  const [deleting, setDeleting] = useState(null);
  const dialog = useRef(null);
  const expanded = mobile ? sidebar : !collapsed;
  const closeButton = useRef(null);
  const openButton = useRef(null);
  const moveToggleFocus = useRef(false);
  const toggleSidebar = useCallback(() => {
    moveToggleFocus.current = true;
    setMenu(null);
    if (mobile) setSidebar(open => !open);
    else setCollapsed(closed => !closed);
  }, [mobile]);
  useLayoutEffect(() => {
    if (moveToggleFocus.current) {
      (expanded ? closeButton : openButton).current?.focus({ preventScroll: true });
      moveToggleFocus.current = false;
    }
  }, [expanded]);
  useEffect(() => {
    try { localStorage.setItem("echomind-sidebar-collapsed", String(collapsed)); }
    catch { /* Keep the in-memory preference when storage is unavailable. */ }
  }, [collapsed]);
  useEffect(() => {
    const shortcut = event => {
      if (event.defaultPrevented || event.repeat || event.isComposing || deleting) return;
      if (event.key === "Escape" && mobile && sidebar && !menu) {
        toggleSidebar();
        return;
      }
      if (!(event.ctrlKey || event.metaKey) || event.altKey || event.shiftKey ||
          event.key.toLowerCase() !== "b" || event.target.isContentEditable ||
          event.target.closest?.("input, textarea, select, [role=textbox]")) return;
      event.preventDefault();
      toggleSidebar();
    };
    window.addEventListener("keydown", shortcut);
    return () => window.removeEventListener("keydown", shortcut);
  }, [toggleSidebar, deleting, mobile, sidebar, menu]);
  const [current, setCurrent] = useState(null);
  const selection = useRef(null);
  async function renameSession(id, title) {
    const result = await api("/sessions/" + id, {
      method: "PATCH", body: JSON.stringify({ title }),
    });
    setSessions(items => items.map(item => item.id === id ? {...item, title: result.title} : item));
    setCurrent(item => item?.id === id ? {...item, title: result.title} : item);
  }
  async function refreshLibrary() {
    setSessions(await api("/sessions"));
  }
  async function openSession(id) {
    const key = "echomind-recording-" + userId;
    if (id) sessionStorage.setItem(key, id);
    else sessionStorage.removeItem(key);
    selection.current = id;
    setActive(id);
    setSidebar(false);
    setCurrent(null);
    if (id)
      try {
        const record = await api("/sessions/" + id);
        if (selection.current === id) setCurrent(record);
      } catch (error) {
        if (error.status === 404 && selection.current === id) openSession(null);
        else setNotice(error.message);
      }
  }
  useEffect(() => {
    const saved = sessionStorage.getItem("echomind-recording-" + userId);
    if (saved) openSession(saved);
    refreshLibrary().catch((error) => setNotice(error.message));
  }, []);
  useEffect(() => {
    const query = matchMedia("(max-width: 1000px)");
    const update = () => {
      setMobile(query.matches);
      setSidebar(false);
    };
    query.addEventListener("change", update);
    return () => query.removeEventListener("change", update);
  }, []);
  useEffect(() => {
    localStorage.setItem("echomind-preview-theme", dark ? "dark" : "light");
  }, [dark]);
  useEffect(() => {
    if (!notice) return;
    const timer = setTimeout(() => setNotice(""), 6000);
    return () => clearTimeout(timer);
  }, [notice]);
  useEffect(() => {
    if (deleting) dialog.current?.showModal();
  }, [deleting]);
  useEffect(() => {
    if (!menu) return;
    const close = (event) => {
      if (!event.target.closest(".session-actions")) setMenu(null);
    };
    const escape = (event) => {
      if (event.key === "Escape") setMenu(null);
    };
    document.addEventListener("click", close);
    document.addEventListener("keydown", escape);
    return () => {
      document.removeEventListener("click", close);
      document.removeEventListener("keydown", escape);
    };
  }, [menu]);
  const select = openSession;
  const filtered = sessions.filter((session) =>
    session.title.toLowerCase().includes(search.toLowerCase()),
  );
  return (
    <div
      onFocusCapture={() => entranceControls.set("visible")}
      className={`workspace ${dark ? "dark" : ""} flex h-screen overflow-hidden`}
    >
      <AmbientDotsBackground dark={dark} />
      {mobile && sidebar && (
        <button
          className="sidebar-scrim"
          aria-label="Close navigation"
          onClick={toggleSidebar}
        />
      )}
      <motion.div
        className="sidebar-slot"
        initial={false}
        animate={{ "--rail-open": expanded ? 1 : 0, opacity: expanded ? 1 : 0 }}
        transition={reduced ? { duration: 0 } : { type: "spring", stiffness: 260, damping: 28 }}
        inert={!expanded}
      >
        <motion.aside
          {...entrance(0, -20, 0, !mobile)}
          id="workspace-sidebar"
          className="sidebar flex flex-col"
          aria-label="Main navigation"
        >
          <div className="sidebar-heading">
            <motion.a
              {...entrance(0.06, 0, 0, !mobile)}
              className="wordmark"
              href="#"
              onClick={(event) => {
                event.preventDefault();
                select(null);
              }}
            >
              <Mark />
              EchoMind<span>.</span>
            </motion.a>
            <button type="button" className="icon-button rail-toggle" ref={closeButton}
              aria-controls="workspace-sidebar" aria-expanded={expanded}
              aria-label="Collapse sidebar" title="Collapse sidebar" onClick={toggleSidebar}>
              <PanelLeftClose size={18} />
            </button>
          </div>
          <TactileButton
            {...entrance(0.12, 0, 0, !mobile)}
            className="new-session"
            onClick={() => select(null)}
          >
            <Plus size={19} />
            New session<span>↗</span>
          </TactileButton>
          <motion.label {...entrance(0.18, 0, 0, !mobile)} className="search">
            <Search size={17} />
            <input
              value={search}
              onChange={(event) => setSearch(event.target.value)}
              placeholder="Search your library"
              aria-label="Search your library"
            />
          </motion.label>
          <motion.nav
            {...entrance(0.24, 0, 0, !mobile)}
            className="library"
            aria-label="Session library"
          >
            {[true, false].map((pinned) => (
              <React.Fragment key={String(pinned)}>
                <h2>{pinned ? "Pinned" : "Recent"}</h2>
                {filtered
                  .filter((session) => session.pinned === pinned)
                  .map((session) => (
                    <div
                      key={session.id}
                      className={`session-row ${active === session.id ? "selected" : ""}`}
                    >
                      {renameId === session.id ? <SessionTitleEditor
                        session={session} save={title => renameSession(session.id, title)}
                        close={() => setRenameId(id => id === session.id ? null : id)}
                      /> : <>
                      <button
                        className="session-select"
                        onClick={() => select(session.id)}
                        title={session.title}
                      >
                        {pinned ? <Pin size={16} /> : <FileText size={16} />}
                        <span>{session.title}</span>
                      </button>
                      <div className="session-actions">
                        <button
                          className="icon-button"
                          aria-label={`Options for ${session.title}`}
                          aria-expanded={menu === session.id}
                          onClick={() =>
                            setMenu(menu === session.id ? null : session.id)
                          }
                        >
                          <MoreHorizontal size={18} />
                        </button>
                        {menu === session.id && (
                          <div className="session-menu">
                            <button
                              onClick={() => {
                                api("/sessions/" + session.id, {
                                  method: "PATCH",
                                  body: JSON.stringify({
                                    pinned: !session.pinned,
                                  }),
                                })
                                  .then(refreshLibrary)
                                  .catch((error) => setNotice(error.message));
                                setMenu(null);
                              }}
                            >
                              <Pin size={16} />
                              {pinned ? "Unpin session" : "Pin session"}
                            </button>
                            <button onClick={() => { setMenu(null); setRenameId(session.id); }}>
                              <Pencil size={16} />Rename session
                            </button>
                            <button
                              className="danger"
                              onClick={() => {
                                setDeleting(session);
                                setMenu(null);
                              }}
                            >
                              <Trash2 size={16} />
                              Delete session
                            </button>
                          </div>
                        )}
                      </div>
                      </>}
                    </div>
                  ))}
              </React.Fragment>
            ))}
            {!filtered.length && (
              <p className="empty-library">
                {search
                  ? "No matching sessions."
                  : "Your recordings will appear here."}
              </p>
            )}
          </motion.nav>
          <motion.footer
            {...entrance(0.3, 0, 0, !mobile)}
            className="sidebar-footer mt-auto border-t p-4"
          >
            <div className="appearance">
              <span>
                {dark ? <Moon size={18} /> : <Sun size={18} />}Appearance
              </span>
              <button
                className="theme-toggle"
                role="switch"
                aria-checked={dark}
                aria-label="Dark mode"
                onClick={() => setDark(!dark)}
              >
                <Sun size={13} />
                <Moon size={13} />
                <motion.span
                  animate={{ x: dark ? 25 : 0 }}
                  transition={{ duration: 0.2 }}
                />
              </button>
            </div>
            <div className="account">
              <span className="avatar">{username.charAt(0).toUpperCase()}</span>
              <div>
                <strong>{username}</strong>
                <span>Personal workspace</span>
              </div>
              <button
                className="icon-button"
                title="Sign out"
                aria-label="Sign out"
                onClick={() =>
                  onSignOut().catch((error) => setNotice(error.message))
                }
              >
                <LogOut size={18} />
              </button>
            </div>
          </motion.footer>
        </motion.aside>
      </motion.div>
      <main className="main-canvas">
        <motion.header
          {...entrance(mobile ? 0 : 0.12, 0, 20)}
          className="topbar"
        >
          <div>
            {!expanded && (
              <button type="button" className="icon-button rail-toggle rail-opener" ref={openButton}
                aria-controls="workspace-sidebar" aria-expanded={false}
                aria-label="Expand sidebar" title="Expand sidebar" onClick={toggleSidebar}>
                <PanelLeftOpen size={18} />
              </button>
            )}
            <span>Workspace</span>
            <span className="breadcrumb-divider">/</span>
            <strong>{current ? "Session notes" : "New session"}</strong>
          </div>
        </motion.header>
        {active && !current ? (
          <p role="status" style={{ padding: 32 }}>
            Loading session…
          </p>
        ) : current ? (
          <SessionView
            key={current.id}
            record={current}
            notify={setNotice}
            entrance={entrance}
            mobile={mobile}
          />
        ) : (
          <UploadView
            notify={setNotice}
            onComplete={async (id) => {
              await refreshLibrary();
              await openSession(id);
            }}
          />
        )}
      </main>
      {notice && (
        <div className="toast" role="status">
          <span>{notice}</span>
          <button
            className="icon-button"
            aria-label="Dismiss message"
            onClick={() => setNotice("")}
          >
            <X size={16} />
          </button>
        </div>
      )}
      {deleting && (
        <dialog
          ref={dialog}
          className="delete-dialog"
          onCancel={() => setDeleting(null)}
        >
          <h2>Delete this session?</h2>
          <p>Remove “{deleting.title}” from this preview library?</p>
          <div>
            <button
              className="secondary"
              autoFocus
              onClick={() => setDeleting(null)}
            >
              Cancel
            </button>
            <button
              className="delete-button"
              onClick={() => {
                api("/sessions/" + deleting.id, { method: "DELETE" })
                  .then(async () => {
                    if (active === deleting.id) await openSession(null);
                    await refreshLibrary();
                  })
                  .catch((error) => setNotice(error.message));
                setDeleting(null);
              }}
            >
              Delete session
            </button>
          </div>
        </dialog>
      )}
    </div>
  );
}
function citationBadges() {
  function visit(node) {
    if (!node.children || node.type === "link") return;
    node.children = node.children.flatMap(child => {
      if (child.type !== "text") { visit(child); return [child]; }
      return child.value.split(/(\[\d+\])/).filter(Boolean).map(value =>
        /^\[\d+\]$/.test(value)
          ? {type:"citation", data:{hName:"span", hProperties:{className:["citation"]}}, children:[{type:"text",value}]}
          : {type:"text",value});
    });
  }
  return visit;
}
const answerPlugins = [remarkGfm, citationBadges];

function TranscriptSources({ sources, openTranscript }) {
  const [expanded, setExpanded] = useState(false);
  const reduced = useReducedMotion();
  return <div className="source">
    <button aria-expanded={expanded} onClick={() => setExpanded(!expanded)}>
      <FileText size={14}/> Transcript sources <ChevronDown size={14}/>
    </button>
    <AnimatePresence initial={false}>
      {expanded && <motion.div initial={{height:0, opacity:0}} animate={{height:"auto", opacity:1}}
        exit={{height:0, opacity:0}} transition={{duration:reduced ? 0 : 0.18}} style={{overflow:"hidden"}}>
        {sources.map(source => <p key={source.citation}><span className="citation">[{source.citation}]</span> {source.text}</p>)}
        <button onClick={openTranscript}>Open full transcript <ArrowUpRight size={14}/></button>
      </motion.div>}
    </AnimatePresence>
  </div>;
}

function SessionView({ record, notify, entrance, mobile }) {
  const [tab, setTab] = useState("summary");
  const [question, setQuestion] = useState("");
  const [focusChat, setFocusChat] = useState(false);
  const conversation = useRef(null);
  const [messages, setMessages] = useState(record.messages),
    [answering, setAnswering] = useState(false),
    [chatError, setChatError] = useState("");
  const [retryChat, setRetryChat] = useState(null);
  const [status, setStatus] = useState("");
  const [editing, setEditing] = useState(null);
  const [draft, setDraft] = useState("");
  const [copied, setCopied] = useState(null);
  const copyTimer = useRef(null);
  const follow = useRef(true);
  const reduced = useReducedMotion();
  useEffect(() => () => clearTimeout(copyTimer.current), []);
  useLayoutEffect(() => {
    const box = conversation.current;
    if (follow.current && box) box.scrollTop = box.scrollHeight;
  }, [messages, status]);
  async function copyMessage(message) {
    try {
      await navigator.clipboard.writeText(message.text);
      setCopied(message.id);
      clearTimeout(copyTimer.current);
      copyTimer.current = setTimeout(() => setCopied(null), 1500);
    } catch { notify("Clipboard access was unavailable."); }
  }
  const tailId = useRef(record.messages.at(-1)?.id ?? null);
  const chatRequest = useRef(null);
  useEffect(() => () => chatRequest.current?.abort(), []);
  const [summary, setSummary] = useState(record.summary);
  const [summaryStage, setSummaryStage] = useState("");
  async function retrySummary() {
    if (summaryStage) return;
    setSummaryStage("queued");
    try {
      const job = await api("/sessions/" + record.id + "/summary", {
        method: "POST",
      });
      await waitForJob(job.id, setSummaryStage);
      const updated = await api("/sessions/" + record.id);
      setSummary(updated.summary);
    } catch (error) {
      notify(error.message);
    } finally {
      setSummaryStage("");
    }
  }
  async function send(text, action = {}) {
    text = text.trim();
    if (chatRequest.current || !text) return;
    const history = messages.filter(m => Number.isInteger(m.id));
    const lastId = tailId.current;
    const start = action.retryId ?? action.editId ?? (action.regenerateId ? history.at(-2)?.id : null);
    const prefix = start == null ? messages : messages.slice(0, messages.findIndex(m => m.id === start));
    const controller = new AbortController();
    const timer = setTimeout(() => controller.abort(new DOMException("Chat timed out.", "TimeoutError")), 170000);
    chatRequest.current = controller;
    const requestId = crypto.randomUUID();
    let prompt = { id: requestId, role: "user", text };
    let reply = { id: requestId + "-reply", role: "assistant", text: "" };
    const render = () => setMessages([...prefix, prompt, ...(reply.text ? [reply] : [])]);
    setEditing(null);
    setRetryChat(null);
    setAnswering(true);
    setQuestion("");
    setChatError("");
    setStatus("Searching transcript…");
    follow.current = true;
    render();
    try {
      await streamChat(record.id, { question: text, requestId, lastId, ...action }, controller.signal, async (type, data) => {
        if (type === "status") {
          if (data.userId) { prompt = { ...prompt, id: data.userId }; if (!action.regenerateId) tailId.current = data.userId; }
          setStatus(data.label);
        } else if (type === "delta") {
          setStatus("");
          const pieces = reduced ? [data.text] : data.text.match(/(?:\S+\s*|\s+)/g) || [];
          const stride = Math.max(1, Math.ceil(pieces.length / 8));
          for (let i = 0; i < pieces.length; i += stride) {
            controller.signal.throwIfAborted();
            reply = { ...reply, text: reply.text + pieces.slice(i, i + stride).join("") };
            render();
            if (i + stride < pieces.length) await new Promise(r => setTimeout(r, 15));
          }
        } else if (type === "complete") {
          prompt = { ...prompt, id: data.userId };
          tailId.current = data.answerId;
          reply = { ...reply, id: data.answerId, text: data.answer, sources: data.sources };
        }
        render();
      });
    } catch (error) {
      const stopped = controller.signal.reason?.name === "AbortError";
      setChatError(stopped ? "" : error.message);
      if (error.code === "provider_busy" && Number.isInteger(prompt.id)) {
        setRetryChat({text, action: action.regenerateId ? {regenerateId:action.regenerateId} : {retryId:prompt.id}});
      }
      if (action.regenerateId) {
        setMessages(reply.text ? [...messages, { ...reply, interrupted: stopped ? "Stopped" : "Interrupted" }] : messages);
      } else if (Number.isInteger(prompt.id)) {
        reply = { ...reply, interrupted: stopped ? "Stopped" : "Interrupted" };
        render();
      } else {
        setMessages(messages);
        setQuestion(text);
      }
      if (controller.signal.aborted) {
        // The server may have committed just before the reader stopped playback.
        try {
          const saved = await api("/sessions/" + record.id, {signal: AbortSignal.timeout(3000)});
          const latest = saved.messages.at(-1);
          if (latest?.id === prompt.id || saved.messages.at(-2)?.id === prompt.id) tailId.current = latest.id;
        } catch { /* A later stale-write check protects newer history. */ }
      }
    } finally {
      clearTimeout(timer);
      chatRequest.current = null;
      setStatus("");
      setAnswering(false);
    }
  }
  const ask = event => { event.preventDefault(); send(question); };
  return (
    <section className={`session-view ${focusChat ? "chat-expanded" : ""}`}>
      <motion.div
        {...entrance(mobile ? 0.08 : 0.2, 0, 20)}
        className="reader-column"
      >
        <motion.header
          {...entrance(mobile ? 0.08 : 0.2)}
          className="session-title"
        >
          <div className="source-label">
            <Headphones size={16} />
            {record.source}
          </div>
          <h1>{record.title}</h1>
          <div className="metadata">
            <span>{record.date}</span>
            <i />
            <span>{record.duration}</span>
            <i />
            <span>{record.words} words</span>
          </div>
        </motion.header>
        <motion.div
          {...entrance(mobile ? 0.16 : 0.28)}
          className="reader-toolbar"
        >
          <Tabs
            label="notes"
            value={tab}
            onChange={setTab}
            items={[
              { id: "summary", label: "Executive summary" },
              { id: "transcript", label: "Full transcript" },
            ]}
          />
          <button
            className="icon-button"
            title="Download notes"
            aria-label={`Download ${tab}`}
            onClick={() =>
              download(
                tab === "summary" ? summary : record.transcript,
                `echomind-${tab}.${tab === "summary" ? "md" : "txt"}`,
              )
            }
          >
            <Download size={19} />
          </button>
        </motion.div>
        <motion.article
          {...entrance(mobile ? 0.24 : 0.36)}
          className="reader-card"
          {...spotlightEvents}
          role="tabpanel"
          aria-labelledby={`notes-${tab}`}
          tabIndex={0}
        >
          {tab === "summary" ? (
            <div className="markdown">
              {!summary && (
                <div>
                  <p>
                    Your transcript is saved. Generate its executive summary
                    when Gemini is available.
                  </p>
                  <button
                    className="secondary"
                    onClick={retrySummary}
                    disabled={!!summaryStage}
                  >
                    {summaryStage || "Generate summary"}
                  </button>
                </div>
              )}
              <Markdown remarkPlugins={[remarkGfm]}>{summary}</Markdown>
            </div>
          ) : (
            <div className="transcript">{record.transcript}</div>
          )}
        </motion.article>
        <p className="reader-footnote">
          <Check size={14} /> Saved in your library
        </p>
      </motion.div>
        <motion.aside
          {...entrance(0.3, mobile ? 0 : 20)}
          className="chat-panel"
          {...spotlightEvents}
          aria-label="Chat with this recording"
        >
          <motion.header {...entrance(0.34)} className="chat-header">
            <div className="assistant-icon">
              <AudioLines size={22} />
            </div>
            <div>
              <h2>Ask EchoMind</h2>
              <p>Answers from this recording</p>
            </div>
            <button
              className="icon-button"
              aria-label={focusChat ? "Restore notes layout" : "Expand chat"}
              onClick={() => setFocusChat(!focusChat)}
            >
              {focusChat ? <X size={17} /> : <ArrowUpRight size={18} />}
            </button>
          </motion.header>
          <motion.div
            {...entrance(0.4)}
            className="conversation"
            onScroll={e => { const box = e.currentTarget; follow.current = box.scrollHeight - box.scrollTop - box.clientHeight < 48; }}
            ref={conversation}
          >
            {!messages.length && (
              <div className="chat-empty">
                <AudioLines size={32} />
                <h3>Go a little deeper.</h3>
                <p>Find a detail, unpack an idea, or pull out the next steps.</p>
                {[
                  "What are the key takeaways?",
                  "What should I follow up on?",
                ].map((text, index) => (
                  <TactileButton
                    {...entrance(0.46 + index * 0.04)}
                    key={text}
                    onClick={() => setQuestion(text)}
                  >
                    {text}
                    <ArrowUpRight size={16} />
                  </TactileButton>
                ))}
              </div>
            )}
            {messages.map((message, index) => (
              <div key={message.id} className={`message ${message.role}`}>
                <span className="message-name">{message.role === "user" ? "You" : "EchoMind"}</span>
                {editing === message.id ? <div className="message-editor">
                  <textarea autoFocus aria-label="Edit question" maxLength={2000} value={draft}
                    onChange={e => setDraft(e.target.value)} onKeyDown={e => {
                      if (e.nativeEvent.isComposing) return;
                      if (e.key === "Escape") setEditing(null);
                      if (e.key === "Enter" && !e.shiftKey) { e.preventDefault(); send(draft, {editId:message.id}); }
                    }}/>
                  <button onClick={() => setEditing(null)}>Cancel</button>
                  <button disabled={!draft.trim()} onClick={() => send(draft, {editId:message.id})}>Save &amp; send</button>
                </div> : <div className="markdown"><Markdown remarkPlugins={message.role === "assistant" ? answerPlugins : [remarkGfm]}>{message.text}</Markdown></div>}
                {message.interrupted && <small>{message.interrupted}</small>}
                {Number.isInteger(message.id) && editing !== message.id && <div className="message-actions">
                  <button title="Copy" aria-label="Copy message" onClick={() => copyMessage(message)}>{copied === message.id ? <Check/> : <Copy/>}</button>
                  {message.role === "user" && <button disabled={answering} title="Edit question" aria-label="Edit question" onClick={() => { setDraft(message.text); setEditing(message.id); }}><Pencil/></button>}
                  {message.role === "assistant" && message.id === tailId.current && messages[index-1]?.role === "user" && <button disabled={answering} title="Regenerate" aria-label="Regenerate" onClick={() => send(messages[index-1].text, {regenerateId:message.id})}><RotateCcw/></button>}
                </div>}
                {!!message.sources?.length && <TranscriptSources sources={message.sources}
                  openTranscript={() => { setTab("transcript"); setFocusChat(false); }}/>}
              </div>
            ))}
          </motion.div>
          <motion.div {...entrance(0.56)} className="composer-wrap">
            {chatError && <p role="alert">{chatError} {retryChat && <button type="button" className="chat-retry" onClick={() => send(retryChat.text, retryChat.action)}>Retry</button>}</p>}
            {status && <p className="chat-status" role="status">{status}</p>}
            <form className="chat-composer" onSubmit={ask}>
              <textarea
                value={question}
                onChange={(event) => setQuestion(event.target.value)}
                placeholder="Ask about this recording…"
                aria-label="Ask about this recording"
                maxLength={2000}
                rows={2}
                onKeyDown={(event) => {
                  if (
                    event.key === "Enter" &&
                    !event.shiftKey &&
                    !event.nativeEvent.isComposing
                  ) {
                    event.preventDefault();
                    ask(event);
                  }
                }}
              />
              <div>
                <span>Grounded in your transcript</span>
                {answering ? <button type="button" aria-label="Stop generating" onClick={() => chatRequest.current?.abort()}><Square size={16}/></button> : <button
                  type="submit"
                  aria-label="Send question"
                  disabled={answering || !question.trim()}
                >
                  <ArrowUp size={19} />
                </button>}
              </div>
            </form>
            <p>Check important details against the source.</p>
          </motion.div>
        </motion.aside>
    </section>
  );
}
const mediaSteps = ["Preparing audio", "Transcribing", "Generating executive summary"];
const mediaPhase = stage => stage === "transcribing" ? 1 : ["indexing","summarizing","complete"].includes(stage) ? 2 : 0;

function ProcessingPanel({stage, started}) {
  const [now, setNow] = useState(Date.now);
  const reduced = useReducedMotion();
  useEffect(() => {
    const timer = setInterval(() => setNow(Date.now()), 1000);
    return () => clearInterval(timer);
  }, []);
  const elapsed = Math.max(0, Math.floor((now-started)/1000));
  const clock = [Math.floor(elapsed/60), elapsed%60].map(n => String(n).padStart(2,"0")).join(":");
  const phase = mediaPhase(stage);
  const detail = stage === "indexing" ? "Indexing your transcript for questions…" :
    ["Getting your recording ready…","Transcribing your recording locally…","Synthesizing key decisions and takeaways…"][phase];
  return <motion.section className="processing-panel" initial={reduced ? false : {opacity:0,y:5}} animate={{opacity:1,y:0}}>
    <div className="processing-head"><AudioLines className="processing-wave" aria-hidden="true"/><time aria-label="Elapsed time">{clock}</time></div>
    <ol>{mediaSteps.map((step,i) => <li key={step} aria-current={i===phase ? "step" : undefined}>
      {i<phase ? <Check size={19}/> : i===phase ? <LoaderCircle className="processing-spin" size={19}/> : <span className="step-marker"/>}{step}</li>)}</ol>
    <div className="processing-track" aria-hidden="true"><i/></div>
    <p role="status">{detail}</p>
  </motion.section>;
}
function UploadView({ notify, onComplete }) {
  const [mode, setMode] = useState("upload");
  const [file, setFile] = useState(null);
  const [url, setUrl] = useState("");
  const [title, setTitle] = useState("");
  const [consent, setConsent] = useState(false);
  const [dragging, setDragging] = useState(false);
  const [recording, setRecording] = useState(false);
  const [audioUrl, setAudioUrl] = useState("");
  const picker = useRef(null);
  const recorder = useRef(null);
  const stream = useRef(null);
  useEffect(
    () => () => {
      stream.current?.getTracks().forEach((track) => track.stop());
    },
    [],
  );
  useEffect(
    () => () => {
      if (audioUrl) URL.revokeObjectURL(audioUrl);
    },
    [audioUrl],
  );
  const selectFile = (candidate) => {
    if (!candidate) return;
    if (!/\.(mp3|mp4)$/i.test(candidate.name))
      return notify("Choose an MP3 or MP4 recording.");
    if (candidate.size > 500 * 1024 * 1024)
      return notify("Choose a file smaller than 500 MB.");
    setSavedSession(null);
    uploadRequest.current = null;
    setFile(candidate);
    setConsent(false);
  };
  const changeMode = (next) => {
    if (recording)
      return notify("Stop your recording before changing input mode.");
    setSavedSession(null);
    uploadRequest.current = null;
    setMode(next);
    setFile(null);
    setAudioUrl("");
    setConsent(false);
  };
  const record = async () => {
    if (recording) {
      recorder.current.stop();
      return;
    }
    try {
      stream.current = await navigator.mediaDevices.getUserMedia({
        audio: true,
      });
      const chunks = [];
      recorder.current = new MediaRecorder(stream.current);
      recorder.current.ondataavailable = (event) => {
        if (event.data.size) chunks.push(event.data);
      };
      recorder.current.onstop = () => {
        stream.current.getTracks().forEach((track) => track.stop());
        const blob = new Blob(chunks, { type: recorder.current.mimeType });
        setAudioUrl(URL.createObjectURL(blob));
        setFile(blob);
        setRecording(false);
        setConsent(false);
      };
      recorder.current.start();
      setRecording(true);
    } catch {
      stream.current?.getTracks().forEach((track) => track.stop());
      notify(
        "Microphone unavailable. Check browser permission and your audio device.",
      );
    }
  };
  const [processing, setProcessing] = useState(""),
    [savedSession, setSavedSession] = useState(null);
  const uploadRequest = useRef(null);
  const submitting = useRef(false);
  const [started, setStarted] = useState(Date.now);
  const monitor = useRef(null);
  async function followJob(job, signal) {
    try {
      const result = await waitForJob(job.id, setProcessing, signal);
      if (!signal.aborted) await onComplete(result.session_id);
    } catch (error) {
      if (signal.aborted) return;
      setSavedSession(error.sessionId || null);
      uploadRequest.current = null;
      notify(error.message);
    } finally {
      if (!signal.aborted) { submitting.current = false; setProcessing(""); }
    }
  }
  useEffect(() => {
    const controller = new AbortController();
    monitor.current = controller;
    api("/jobs", {signal:controller.signal}).then(jobs => {
      if (controller.signal.aborted || submitting.current || !jobs.length) return;
      submitting.current = true;
      setStarted(jobs[0].started_at ? jobs[0].started_at * 1000 : Date.now());
      setProcessing(jobs[0].stage);
      return followJob(jobs[0], controller.signal);
    }).catch(error => { if (!controller.signal.aborted) notify(error.message); });
    return () => controller.abort();
  }, []);
  async function handleMediaUpload(event) {
    event.preventDefault();
    if (submitting.current) return;
    submitting.current = true;
    setStarted(Date.now());
    setProcessing(savedSession ? "indexing" : "uploading");
    try {
      let job;
      if (savedSession)
        job = await api("/sessions/" + savedSession + "/summary", {
          method: "POST",
        });
      else {
        uploadRequest.current ||= crypto.randomUUID();
        const data = new FormData();
        data.append("requestId", uploadRequest.current);
        data.append("title", title);
        data.append("consent", String(consent));
        if (mode === "youtube") data.append("url", url);
        else
          data.append(
            "file",
            file,
            file.name ||
              "microphone." + (file.type.includes("mp4") ? "mp4" : "webm"),
          );
        job = await api("/media", { method: "POST", body: data });
      }
      await followJob(job, monitor.current.signal);
    } catch (error) {
      if (monitor.current.signal.aborted) return;
      if (error.sessionId) setSavedSession(error.sessionId);
      uploadRequest.current = null;
      notify(error.message);
      submitting.current = false;
      setProcessing("");
    }
  }
  const submit = handleMediaUpload;
  return (
    <section className="upload-view">
      <header>
        <span className="upload-emblem">
          <AudioLines size={31} />
        </span>
        <h1>Make room for the ideas.</h1>
        <p>Bring a recording. Leave with clarity.</p>
      </header>
      <form className="upload-card" onSubmit={submit} {...spotlightEvents}>
        <div className="upload-card-heading">
          <h2>New recording</h2>
          <span>Up to 500 MB</span>
        </div>
        {processing ? <ProcessingPanel stage={processing} started={started}/> : <>
        <Tabs
          label="input"
          value={mode}
          onChange={changeMode}
          items={[
            {
              id: "upload",
              label: "Upload media",
              icon: <CloudUpload size={17} />,
            },
            { id: "youtube", label: "YouTube", icon: <Video size={17} /> },
            { id: "mic", label: "Live mic", icon: <Mic size={17} /> },
          ]}
        />
        <div
          className="input-panel"
          role="tabpanel"
          aria-labelledby={`input-${mode}`}
        >
          {mode === "upload" && (
            <>
              <input
                ref={picker}
                type="file"
                accept=".mp3,.mp4"
                hidden
                onChange={(event) => selectFile(event.target.files[0])}
              />
              <TactileButton
                type="button"
                className={`dropzone ${dragging ? "dragging" : ""}`}
                onClick={() => picker.current.click()}
                onDragOver={(event) => {
                  event.preventDefault();
                  setDragging(true);
                }}
                onDragLeave={() => setDragging(false)}
                onDrop={(event) => {
                  event.preventDefault();
                  setDragging(false);
                  selectFile(event.dataTransfer.files[0]);
                }}
              >
                <span className="upload-icon">
                  <CloudUpload size={28} />
                </span>
                <strong>Drop your recording here</strong>
                <span>
                  or <b>browse files</b> on your computer
                </span>
                <small>MP3 or MP4</small>
              </TactileButton>
              {file && (
                <div className="file-row">
                  <FileAudio size={21} />
                  <span>
                    <strong>{file.name}</strong>
                    <small>{(file.size / 1024 / 1024).toFixed(1)} MB</small>
                  </span>
                  <button
                    type="button"
                    className="icon-button"
                    aria-label="Remove file"
                    onClick={() => {
                      setFile(null);
                      picker.current.value = "";
                    }}
                  >
                    <X size={17} />
                  </button>
                </div>
              )}
            </>
          )}
          {mode === "youtube" && (
            <div className="youtube-field">
              <Video size={30} />
              <label htmlFor="youtube-url">YouTube video URL</label>
              <input
                id="youtube-url"
                type="url"
                required
                placeholder="https://www.youtube.com/watch?v=…"
                value={url}
                onChange={(event) => {
                  setSavedSession(null);
                  uploadRequest.current = null;
                  setUrl(event.target.value);
                  setConsent(false);
                }}
              />
              <p>Use a single public video.</p>
            </div>
          )}
          {mode === "mic" && (
            <div className="microphone">
              <button
                type="button"
                className={`record-button ${recording ? "recording" : ""}`}
                aria-label={recording ? "Stop recording" : "Start recording"}
                onClick={record}
              >
                {recording ? <Square size={23} /> : <Mic size={28} />}
              </button>
              <strong>
                {recording ? "Recording…" : "Capture an idea, out loud."}
              </strong>
              <span>
                {recording
                  ? "Select stop when you’re finished."
                  : "Your microphone is ready when you are."}
              </span>
              {audioUrl && <audio controls src={audioUrl} />}
            </div>
          )}
        </div>
        <label className="field-label" htmlFor="recording-title">
          Session title <span>Optional</span>
        </label>
        <input
          id="recording-title"
          value={title}
          onChange={(event) => setTitle(event.target.value)}
          placeholder="Give this recording a name"
          maxLength={200}
        />
        <label className="consent">
          <input
            type="checkbox"
            checked={consent}
            onChange={(event) => setConsent(event.target.checked)}
          />
          I own this media or have permission to process it.
        </label></>}
          <TactileButton
          className="primary-cta"
          disabled={
            !!processing ||
            (!savedSession && (!consent || recording || (mode === "youtube" ? !url.trim() : !file)))
          }
        >
          {processing ? ["Preparing…","Transcribing…","Summarizing…"][mediaPhase(processing)] : savedSession ? "Retry summary" : "Create summary"}
          {processing ? <LoaderCircle className="processing-spin" size={19}/> : <ArrowUpRight size={19} />}
        </TactileButton>
      </form>
      <p className="upload-footnote">
        <Headphones size={15} />
        Lectures, conversations, and everything worth remembering.
      </p>
    </section>
  );
}
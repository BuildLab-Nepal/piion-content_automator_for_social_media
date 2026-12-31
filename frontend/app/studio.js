"use client";

import { useCallback, useEffect, useState } from "react";
import Platforms from "./platforms";
import Pipeline from "./pipeline";
import { request, workspacePath } from "./api-client";
import Brand from "./brand";
import { RevisionHistory, Templates } from "./template-views";
import { Button, Empty, Heading, Projects, Publishing, Sources } from "./views";

const navigation = [
  ["pipeline", "Pipeline"],
  ["sources", "Sources"],
  ["templates", "Templates"],
  ["brand", "Brand"],
  ["platforms", "Platforms"],
  ["publishing", "Publishing"],
  ["projects", "Projects"],
];
const ownerSections = new Set(["platforms"]);
const sections = Object.fromEntries(navigation);
// Older links keep working: each maps to [section, focus] in the simplified navigation.
const legacySections = {
  overview: ["pipeline", ""],
  inbox: ["pipeline", "needs_brief"],
  studio: ["pipeline", "draft"],
  review: ["pipeline", "in_review"],
  schedule: ["pipeline", "approved"],
  integrations: ["platforms", ""],
  facebook: ["platforms", "facebook"],
  linkedin: ["platforms", "linkedin"],
};
const roleLabels = { owner: "Owner", editor: "Editor", reviewer: "Reviewer" };
const emptyData = { sources: [], items: [], drafts: [], deliveries: [] };
const resources = Object.keys(emptyData);

export default function Studio() {
  const [section, setSection] = useState("pipeline");
  const [focus, setFocus] = useState("");
  const [subpath, setSubpath] = useState("");
  const [workspaces, setWorkspaces] = useState(null);
  const [workspaceId, setWorkspaceId] = useState(null);
  const [data, setData] = useState(emptyData);
  const [dataWorkspace, setDataWorkspace] = useState(null);
  const [pending, setPending] = useState(false);
  const [loadError, setLoadError] = useState("");
  const [actionError, setActionError] = useState("");
  const [notice, setNotice] = useState("");
  const [refresh, setRefresh] = useState(0);
  const [retry, setRetry] = useState(0);
  const [templateState, setTemplateState] = useState(null);
  const workspace = workspaces?.find(({ id }) => id === workspaceId);
  const canPublish = workspace?.role === "owner";
  const canEdit = canPublish || workspace?.role === "editor";
  const canReview = canPublish || workspace?.role === "reviewer";
  const ready = dataWorkspace === workspaceId;
  const registry = templateState?.workspaceId === workspaceId ? templateState.registry : null;
  const templateError = templateState?.workspaceId === workspaceId ? templateState.error : "";

  useEffect(() => {
    const readHash = () => {
      const fragment = window.location.hash.slice(1);
      if (fragment === "workspace-content") return;
      if (Object.hasOwn(legacySections, fragment)) {
        const [target, hint] = legacySections[fragment];
        setSection(target);
        setFocus(hint);
        window.history.replaceState(null, "", "#" + target);
        return;
      }
      // Nested routes such as #templates/news-card keep the section and pass the rest down.
      const [base, ...rest] = fragment.split("/");
      setFocus("");
      setSection(Object.hasOwn(sections, base) ? base : "pipeline");
      setSubpath(Object.hasOwn(sections, base) ? decodeURIComponent(rest.join("/")) : "");
    };
    readHash();
    window.addEventListener("hashchange", readHash);
    return () => window.removeEventListener("hashchange", readHash);
  }, []);

  useEffect(() => {
    const controller = new AbortController();
    request("/workspaces/", { signal: controller.signal })
      .then((list) => {
        const savedId = Number(window.localStorage.getItem("social-studio.workspace"));
        const savedWorkspace = list.find(({ id }) => id === savedId);
        setWorkspaces(list);
        setWorkspaceId((current) => list.some(({ id }) => id === current) ? current : savedWorkspace?.id ?? list[0]?.id ?? null);
        setLoadError("");
      })
      .catch((error) => {
        if (error.name !== "AbortError") setLoadError(`Could not load projects. ${error.message}`);
      });
    return () => controller.abort();
  }, [retry]);

  useEffect(() => {
    if (workspaceId === null) return;
    const controller = new AbortController();
    Promise.all(resources.map((resource) => request(workspacePath(workspaceId, resource), { signal: controller.signal })))
      .then((results) => {
        if (controller.signal.aborted) return;
        setData(Object.fromEntries(resources.map((resource, index) => [resource, results[index]])));
        setDataWorkspace(workspaceId);
        setLoadError("");
      })
      .catch((error) => {
        if (error.name !== "AbortError") setLoadError(`Could not load the project. ${error.message}`);
      });
    return () => controller.abort();
  }, [workspaceId, refresh, retry]);

  useEffect(() => {
    if (workspaceId === null) return;
    const controller = new AbortController();
    request(workspacePath(workspaceId, "templates"), { signal: controller.signal })
      .then((result) => {
        if (!controller.signal.aborted) setTemplateState({ workspaceId, registry: result });
      })
      .catch((error) => {
        if (!controller.signal.aborted) setTemplateState({ workspaceId, error: "Could not load templates. " + error.message });
      });
    return () => controller.abort();
  }, [workspaceId, refresh, retry]);

  const loadRevisions = useCallback((id, signal) => {
    return request(workspacePath(workspaceId, "drafts/" + id + "/revisions"), { signal });
  }, [workspaceId]);

  const refreshPreview = useCallback(() => setRefresh((value) => value + 1), []);

  function navigate(to) {
    setActionError("");
    setNotice("");
    setFocus("");
    const [base, ...rest] = to.split("/");
    setSection(base);
    setSubpath(rest.join("/"));
    window.location.hash = to;
  }

  function switchWorkspace(id) {
    setWorkspaceId(id);
    setActionError("");
    setNotice("");
    setLoadError("");
    window.localStorage.setItem("social-studio.workspace", String(id));
  }

  async function mutate(path, { method = "POST", body, success, navigateTo, onResult } = {}) {
    if (pending) return null;
    setPending(true);
    setActionError("");
    setNotice("");
    try {
      const result = await request(path, { method, body });
      onResult?.(result);
      setRefresh((value) => value + 1);
      if (navigateTo) navigate(navigateTo);
      if (success) setNotice(success);
      return result ?? true;
    } catch (error) {
      setActionError(error.message);
      return null;
    } finally {
      setPending(false);
    }
  }

  const inWorkspace = (resource) => workspacePath(workspaceId, resource);
  function storeDraft(draft) {
    if (!draft?.id) return;
    setData((current) => {
      const exists = current.drafts.some(({ id }) => id === draft.id);
      return { ...current, drafts: exists ? current.drafts.map((entry) => entry.id === draft.id ? draft : entry) : [draft, ...current.drafts] };
    });
  }

  const draftMessages = {
    submit: "Draft submitted for approval.",
    approve: "Revision approved.",
    "request-changes": "Changes requested.",
  };
  const onDraftAction = (id, action, fields) => {
    const draft = data.drafts.find((entry) => entry.id === id);
    return mutate(inWorkspace(`drafts/${id}/${action}`), {
      body: { revision: draft?.revision, ...fields },
      success: draftMessages[action],
      onResult: storeDraft,
    });
  };

  function view() {
    if (loadError && (!workspaces || !ready)) {
      return <><Heading title="Workspace unavailable" /><div className="actions"><a href="/api/account/">Sign in</a><Button type="button" onClick={() => { setLoadError(""); setRetry((value) => value + 1); }}>Retry</Button></div></>;
    }
    if (workspaces === null) return <p role="status">Loading projects…</p>;
    if (section === "projects" || !workspaces.length) {
      return (
        <Projects
          workspaces={workspaces}
          workspaceId={workspaceId}
          pending={pending}
          onSwitch={(id) => { switchWorkspace(id); navigate("pipeline"); }}
          onCreate={(body) => mutate("/workspaces/", {
            body,
            success: "Project created.",
            onResult: (project) => {
              setWorkspaces((list) => [...list, project]);
              switchWorkspace(project.id);
            },
          })}
        />
      );
    }
    if (!ready) return <p role="status">Loading project…</p>;

    switch (section) {
      case "sources":
        return <Sources key={workspaceId} sources={data.sources} pending={pending} navigate={navigate} canEdit={canEdit}
          onCreate={(body) => mutate(inWorkspace("sources"), { body, success: "Source added." })}
          onRefresh={(id) => mutate(inWorkspace("sources/" + id + "/refresh"), { success: "Feed refreshed." })} />;
      case "templates":
        return <Templates
          key={workspaceId}
          workspaceId={workspaceId}
          templateKey={subpath}
          navigate={navigate}
          registry={registry}
          error={templateError}
          pending={pending}
          canEdit={canEdit}
          onAction={(resource, body, success) => mutate(inWorkspace(resource), { body, success })}
          retry={() => {
            setTemplateState(null);
            setRetry((value) => value + 1);
          }}
        />;
      case "brand":
        return <><Heading title="Brand" description="Name, logos, colors and contact details used by every template in this project." /><Brand key={workspaceId} workspaceId={workspaceId} canEdit={canEdit} /></>;
      case "platforms":
        if (!canPublish) return <Empty>The project owner manages social connections.</Empty>;
        return <><Heading title="Platforms" description="Every account this project publishes to, and where each post will go." /><Platforms key={workspaceId} workspaceId={workspaceId} projectName={workspace?.name} /></>;
      case "publishing":
        return <Publishing deliveries={data.deliveries} timezone={workspace?.timezone} />;
      default:
        return <Pipeline
          key={workspaceId}
          workspace={workspace}
          workspaceId={workspaceId}
          items={data.items}
          drafts={data.drafts}
          deliveries={data.deliveries}
          registry={registry}
          refreshKey={refresh}
          initialStage={focus}
          canEdit={canEdit}
          canReview={canReview}
          canPublish={canPublish}
          pending={pending}
          navigate={navigate}
          refreshPreview={refreshPreview}
          renderHistory={(draft) => <RevisionHistory key={`${draft.id}-${draft.revision}-${draft.render_status}`} draft={draft} load={loadRevisions} />}
          onSaveBrief={(id, body) => mutate(inWorkspace(`items/${id}/brief`), { method: "PUT", body, success: "Brief saved." })}
          onCreateDraft={(id) => mutate(inWorkspace(`items/${id}/draft`), { success: "Draft created.", onResult: storeDraft })}
          onApplyBrief={(id) => mutate(inWorkspace(`items/${id}/brief/apply`), { success: "Draft updated from the brief.", onResult: storeDraft })}
          onSaveDraft={(id, body) => mutate(inWorkspace(`drafts/${id}`), { method: "PATCH", body, success: "Draft changes saved.", onResult: storeDraft })}
          onDraftAction={onDraftAction}
          onSchedule={(draft, body) => mutate(inWorkspace(`drafts/${draft.id}/schedule`), {
            body: { ...body, revision: draft.revision },
            success: "Deliveries scheduled.",
            onResult: (deliveries) => setData((current) => {
              const updatedIds = new Set(deliveries.map(({ id }) => id));
              return { ...current, deliveries: [...deliveries, ...current.deliveries.filter(({ id }) => !updatedIds.has(id))] };
            }),
          })}
        />;
    }
  }

  return (
    <div className="studio-shell">
      <a className="skip-link" href="#workspace-content">Skip to workspace content</a>
      <aside className="sidebar">
        <a className="brand" href="#pipeline"><span className="brand-mark" aria-hidden="true">S</span> Social Studio</a>
        {workspaces?.length ? (
          <label className="workspace-switch"><span>Active project</span>
            <select aria-label="Active project" value={workspaceId ?? ""} disabled={pending} onChange={(event) => {
              switchWorkspace(Number(event.target.value));
              // Brand and template pages stay open so the new project's branding is visible at once.
              navigate(section === "brand" || section === "templates" ? (subpath ? section + "/" + subpath : section) : "pipeline");
            }}>
              {workspaces.map((project) => <option key={project.id} value={project.id}>{project.name}</option>)}
            </select>
          </label>
        ) : <p className="workspace-switch">Project workspace</p>}
        <nav aria-label="Workspace" className="navigation">
          {navigation.filter(([id]) => !ownerSections.has(id) || canPublish).map(([id, name]) => (
            <a
              key={id}
              href={`#${id}`}
              aria-current={section === id ? "page" : undefined}
              onClick={(event) => { event.preventDefault(); navigate(id); }}
            >{name}</a>
          ))}
        </nav>
        <a className="sidebar-footer" href="/api/account/">Account</a>
      </aside>
      <div className="workspace">
        <header className="workspace-header">
          <p>{workspace?.name || "Workspace"} <span aria-hidden="true">/</span> {sections[section]}</p>
          {workspace && <span className="workspace-role">{roleLabels[workspace.role]}</span>}
        </header>
        <main className="workspace-content" id="workspace-content" tabIndex={-1} aria-busy={pending}>
          {loadError && <p className="message message-error" role="alert">{loadError}</p>}
          {actionError && <p className="message message-error" role="alert">{actionError}</p>}
          {notice && <p className="message message-success" role="status">{notice}</p>}
          {view() || <Empty>No information available.</Empty>}
        </main>
      </div>
    </div>
  );
}

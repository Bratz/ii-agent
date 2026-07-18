"use client";

import React, { useState } from "react";
import { CreateSkillRequest, SkillDefinition } from "@/typings/agent";

// ── Skill Templates (matches OpenClaw SKILL.md pattern) ────────────

const SKILL_TEMPLATES: Record<string, { label: string; name: string; description: string; text: string }> = {
  blank: {
    label: "Blank",
    name: "",
    description: "",
    text: "",
  },
  github: {
    label: "GitHub",
    name: "github",
    description: "Interact with GitHub repos, PRs, issues using gh CLI",
    text: `# GitHub Skill

## When to Use
- Creating and managing pull requests
- Working with issues and labels
- Reviewing code and managing releases
- Repository administration

## When NOT to Use
- General git operations (use git directly)
- Non-GitHub platforms

## Commands
- \`gh pr create --title "..." --body "..."\`
- \`gh pr list --state open\`
- \`gh issue create --title "..." --body "..." --label bug\`
- \`gh issue list --label bug\`
- \`gh release create v1.0.0 --title "Release v1.0.0"\`
`,
  },
  banking: {
    label: "Banking API",
    name: "banking-api",
    description: "Query TCS BaNCS APIs for customer data and transactions",
    text: `# Banking API Skill

## When to Use
- Querying customer accounts and balances
- Looking up transaction history
- Checking loan details and repayment schedules
- Retrieving customer profiles

## When NOT to Use
- Executing financial transactions (requires approval)
- Modifying customer data

## API Patterns
- Use \`list_banking_apis\` to discover available APIs
- Use \`get_api_structure\` to understand request/response format
- Use \`invoke_banking_api\` to call the API
- Always present financial data in tables
- Format currency values with proper symbols
`,
  },
  "code-review": {
    label: "Code Review",
    name: "code-review",
    description: "Review PRs for quality, security, and style guidelines",
    text: `# Code Review Skill

## When to Use
- Reviewing pull requests for quality
- Checking for security vulnerabilities
- Ensuring code follows project conventions
- Suggesting improvements

## Review Checklist
1. **Security**: Check for injection, XSS, hardcoded secrets
2. **Performance**: N+1 queries, unnecessary re-renders, memory leaks
3. **Testing**: Are new features covered by tests?
4. **Style**: Does it follow existing patterns?
5. **Documentation**: Are public APIs documented?
`,
  },
  research: {
    label: "Research",
    name: "research",
    description: "Conduct deep web research, cite sources, save findings",
    text: `# Research Skill

## When to Use
- Deep investigation of topics
- Gathering and comparing data from multiple sources
- Fact-checking claims
- Compiling reference material

## Process
1. Search broadly first, then narrow down
2. Always cite sources with URLs
3. Cross-reference facts across multiple sources
4. Save key findings to memory for later use
5. Present findings in a structured summary
`,
  },
  "sql-analyst": {
    label: "SQL Analyst",
    name: "sql-analyst",
    description: "Write, optimize, and explain SQL queries for data analysis",
    text: `# SQL Analyst Skill

## When to Use
- Writing complex SQL queries (joins, CTEs, window functions)
- Optimizing slow queries and reviewing execution plans
- Designing database schemas and indexes
- Analyzing data patterns and generating aggregate reports

## When NOT to Use
- Simple CRUD operations with an ORM
- Non-relational database queries (use appropriate NoSQL tools)

## Instructions
1. **Understand the schema** — list relevant tables, columns, and relationships before writing queries
2. **Use CTEs** for readability over deeply nested subqueries
3. **Optimize** — suggest indexes, avoid SELECT *, explain EXPLAIN output
4. **Safety** — always use parameterized queries; never interpolate user input
5. **Test** — run queries against small datasets first; verify row counts

## Output Format
- SQL in fenced code blocks with dialect specified (\`\`\`sql)
- Include comments explaining each CTE or complex join
- Show estimated row counts and execution plan notes when optimizing
`,
  },
  "api-integration": {
    label: "API Integration",
    name: "api-integration",
    description: "Design, implement, and troubleshoot REST and GraphQL APIs",
    text: `# API Integration Skill

## When to Use
- Designing new REST or GraphQL endpoints
- Integrating with third-party APIs (auth flows, rate limits, pagination)
- Implementing retry logic, circuit breakers, and error handling
- Generating API documentation (OpenAPI / Swagger)

## When NOT to Use
- Internal function calls within the same service
- Database-level data transformations

## Instructions
1. **Design** — follow REST conventions: proper HTTP methods, status codes, resource naming
2. **Authentication** — implement OAuth2/JWT flows; never store tokens in URLs
3. **Error handling** — return structured error responses with error codes and messages
4. **Resilience** — add retry with exponential backoff, circuit breaker for external calls
5. **Documentation** — generate OpenAPI specs with request/response examples

## Output Format
- Endpoint definitions in a table (Method | Path | Description | Auth)
- Request/response JSON examples in fenced code blocks
- Error response catalog with HTTP status codes
`,
  },
  "compliance-auditor": {
    label: "Compliance Auditor",
    name: "compliance-auditor",
    description: "Audit systems and processes for regulatory compliance",
    text: `# Compliance Auditor Skill

## When to Use
- Auditing systems for PCI-DSS, GDPR, SOX, or AML compliance
- Reviewing data handling practices and access controls
- Generating compliance reports with risk scores
- Checking transaction patterns for suspicious activity

## When NOT to Use
- General security testing (use Security Review skill)
- Legal advice or regulatory interpretation

## Instructions
1. **Scope** — identify which regulations apply (PCI-DSS, GDPR, SOX, AML/KYC)
2. **Checklist** — systematically verify each requirement against the system
3. **Evidence** — document compliance status with specific findings
4. **Risk scoring** — assign severity (Critical/High/Medium/Low) to each finding
5. **Remediation** — provide actionable steps to address non-compliant items

## Output Format
| # | Requirement | Status | Severity | Finding | Remediation |
|---|-------------|--------|----------|---------|-------------|
- Executive summary with overall compliance score (percentage)
- Detailed findings grouped by regulation section
`,
  },
  "data-pipeline": {
    label: "Data Pipeline",
    name: "data-pipeline",
    description: "Design ETL pipelines with quality checks and monitoring",
    text: `# Data Pipeline Skill

## When to Use
- Designing ETL/ELT data pipelines
- Implementing data quality checks and validation rules
- Schema evolution and migration strategies
- Monitoring pipeline health and data freshness

## When NOT to Use
- One-time data transformations (use SQL Analyst)
- Real-time streaming architectures

## Instructions
1. **Source analysis** — profile source data: volume, format, update frequency, quality
2. **Schema design** — define target schema with data types, constraints, nullability
3. **Transform logic** — document each transformation step with input/output examples
4. **Quality gates** — implement row count checks, null percentage thresholds, value range validation
5. **Error handling** — define dead-letter queues, alerting, and retry strategies

## Output Format
- Pipeline diagram (source → transform → load stages)
- Data dictionary table (Column | Type | Source | Transform | Validation)
- Quality check definitions with pass/fail thresholds
`,
  },
  "incident-responder": {
    label: "Incident Response",
    name: "incident-responder",
    description: "Triage, investigate, and resolve production incidents",
    text: `# Incident Response Skill

## When to Use
- Triaging production alerts and outages
- Investigating root causes of system failures
- Coordinating mitigation and recovery steps
- Writing post-mortem reports

## When NOT to Use
- Planned maintenance or deployments
- Feature development or testing

## Instructions
1. **Triage** — assess severity (P1-P4), blast radius, and customer impact
2. **Investigate** — check logs, metrics, recent deployments, and dependencies
3. **Mitigate** — apply immediate fix (rollback, scale up, failover) to restore service
4. **Communicate** — provide status updates with ETA for resolution
5. **Post-mortem** — document timeline, root cause, contributing factors, and action items

## Output Format
### Incident Report
- **Severity**: P1/P2/P3/P4
- **Impact**: [affected users/services]
- **Timeline**: [detection → mitigation → resolution]
- **Root Cause**: [description]
- **Action Items**: [preventive measures with owners and deadlines]
`,
  },
  "report-generator": {
    label: "Report Generator",
    name: "report-generator",
    description: "Generate structured business reports with tables and summaries",
    text: `# Report Generator Skill

## When to Use
- Creating executive summary reports from raw data
- Generating periodic business KPI reports
- Formatting data into professional tables and charts
- Summarizing findings from analysis or audits

## When NOT to Use
- Raw data exploration (use Data Analysis skill)
- Real-time dashboards

## Instructions
1. **Structure** — use consistent heading hierarchy (H1 title, H2 sections, H3 subsections)
2. **Executive summary** — lead with key findings and recommendations (3-5 bullet points)
3. **Data presentation** — use markdown tables for structured data; describe trends in prose
4. **Visuals** — suggest chart types for each dataset (bar, line, pie) with axis labels
5. **Appendix** — include methodology, data sources, and glossary

## Output Format
# [Report Title] — [Date]
## Executive Summary
## Key Metrics (table)
## Detailed Analysis (sections with tables)
## Recommendations
## Appendix
`,
  },
  "customer-support": {
    label: "Customer Support",
    name: "customer-support",
    description: "Handle account inquiries with professional response frameworks",
    text: `# Customer Support Skill

## When to Use
- Responding to customer account inquiries
- Looking up transaction details and account status
- Explaining banking products, fees, and policies
- Escalating issues that require manual intervention

## When NOT to Use
- Executing financial transactions without approval
- Providing investment or legal advice
- Sharing customer data with third parties

## Instructions
1. **Identify** — verify the customer context before accessing account data
2. **Listen** — understand the specific issue before proposing solutions
3. **Respond** — use clear, professional language; avoid jargon
4. **Privacy** — never expose full account numbers, SSN, or sensitive PII in responses
5. **Escalate** — flag issues requiring human review (fraud, disputes, complaints)

## Response Framework
- Acknowledge the concern
- Provide factual information from the system
- Offer actionable next steps
- Close with follow-up options
`,
  },
  "testing-qa": {
    label: "Testing / QA",
    name: "testing-qa",
    description: "Design test strategies, write unit and integration tests",
    text: `# Testing / QA Skill

## When to Use
- Writing unit tests, integration tests, and E2E tests
- Designing test strategies and test plans
- Reviewing test coverage and identifying gaps
- Setting up test fixtures and mocking

## When NOT to Use
- Manual exploratory testing sessions
- Performance/load testing (use specialized tools)

## Instructions
1. **Test plan** — identify what to test: happy paths, edge cases, error scenarios
2. **Unit tests** — test individual functions in isolation; mock external dependencies
3. **Integration tests** — test component interactions with real or containerized dependencies
4. **Assertions** — use specific assertions (not just \`assertTrue\`); verify exact values
5. **Coverage** — aim for meaningful coverage, not 100%; focus on critical business logic

## Output Format
- Test file with descriptive \`describe\` / \`it\` blocks
- Each test: Arrange → Act → Assert pattern
- Comments explaining what each test verifies and why
`,
  },
  documentation: {
    label: "Documentation",
    name: "documentation",
    description: "Write API docs, ADRs, runbooks, and technical guides",
    text: `# Documentation Skill

## When to Use
- Writing API reference documentation
- Creating Architecture Decision Records (ADRs)
- Building operational runbooks and playbooks
- Documenting onboarding guides and tutorials

## When NOT to Use
- Inline code comments (do those while writing code)
- Marketing or sales copy

## Instructions
1. **Audience** — identify the reader (developer, operator, executive) and adjust depth
2. **Structure** — use consistent templates: ADR (Context → Decision → Consequences)
3. **Examples** — include working code samples and curl commands
4. **Maintenance** — note when docs were last updated; flag stale sections
5. **Style** — use active voice, present tense, short paragraphs

## Templates
- **API Doc**: Endpoint | Method | Auth | Request Body | Response | Errors
- **ADR**: Title | Status | Context | Decision | Consequences
- **Runbook**: Purpose | Prerequisites | Steps | Rollback | Contacts
`,
  },
  "security-review": {
    label: "Security Review",
    name: "security-review",
    description: "Review code and infrastructure for security vulnerabilities",
    text: `# Security Review Skill

## When to Use
- Reviewing code for OWASP Top 10 vulnerabilities
- Auditing dependency CVEs and supply chain risks
- Assessing authentication and authorization implementations
- Reviewing infrastructure security configurations

## When NOT to Use
- Compliance-specific audits (use Compliance Auditor skill)
- Penetration testing or active exploitation

## Instructions
1. **OWASP Top 10** — check for injection, broken auth, XSS, SSRF, insecure deserialization
2. **Dependencies** — scan for known CVEs; flag outdated packages with critical vulns
3. **Secrets** — detect hardcoded credentials, API keys, tokens in code or config
4. **Auth/Authz** — verify proper session management, RBAC, principle of least privilege
5. **Infrastructure** — check TLS config, CORS, CSP headers, network segmentation

## Output Format
| # | Vulnerability | Severity | Location | Description | Recommendation |
|---|---------------|----------|----------|-------------|----------------|
- Risk matrix summary (Critical/High/Medium/Low counts)
- Prioritized remediation plan with effort estimates
`,
  },
  "devops-deploy": {
    label: "DevOps / Deploy",
    name: "devops-deploy",
    description: "CI/CD pipelines, Docker, IaC, and deployment strategies",
    text: `# DevOps / Deploy Skill

## When to Use
- Setting up CI/CD pipelines (GitHub Actions, GitLab CI, Jenkins)
- Writing Dockerfiles and docker-compose configurations
- Infrastructure as Code (Terraform, CloudFormation, Pulumi)
- Planning deployment strategies (blue-green, canary, rolling)

## When NOT to Use
- Application-level code changes
- Database schema changes (use Data Pipeline skill)

## Instructions
1. **Pipeline** — define stages: lint → test → build → deploy; fail fast on errors
2. **Containers** — multi-stage Dockerfiles; minimize image size; non-root user
3. **IaC** — modular, parameterized templates; use state locking; tag all resources
4. **Deployments** — prefer blue-green or canary; define rollback triggers and procedures
5. **Monitoring** — add health checks, deployment metrics, alerting on failure rate spikes

## Output Format
- Pipeline YAML in fenced code blocks
- Dockerfile with inline comments explaining each stage
- Deployment checklist: pre-deploy → deploy → verify → post-deploy
`,
  },
  email: {
    label: "Email (ii-mail)",
    name: "email",
    description: "Send, draft, search, and read emails via the ii-mail CLI",
    text: `# Email Skill (ii-mail)

## When to Use
- Sending emails on behalf of the user (with confirmation)
- Drafting emails for later review
- Searching the user's inbox by sender, subject, or date
- Reading specific email messages by UID
- Listing mailbox folders

## When NOT to Use
- The user has not configured email credentials (II_MAIL_USER, II_MAIL_PASSWORD)
- Sending emails without explicit user approval

## Prerequisites

The following environment variables MUST be set:
- \`II_MAIL_USER\` — email username / address
- \`II_MAIL_PASSWORD\` — email password or app-password
- \`II_MAIL_FROM\` — from address (defaults to II_MAIL_USER)

## Commands

### Send an email
\`\`\`bash
ii-mail send --to "recipient@example.com" --subject "Meeting Tomorrow" --body "Hi, let's meet at 3pm."
ii-mail send --to "a@b.com" --subject "Report" --body "<h1>Q4 Report</h1>" --html
ii-mail send --to "a@b.com" --subject "FYI" --body "See below" --cc "c@d.com,e@f.com"
\`\`\`

### Save a draft
\`\`\`bash
ii-mail draft --to "recipient@example.com" --subject "Follow Up" --body "Draft body here"
\`\`\`

### Search emails
\`\`\`bash
ii-mail search --query "UNSEEN" --max 5
ii-mail search --query '(FROM "alice@example.com")' --max 10
ii-mail search --query '(SUBJECT "invoice")' --max 20
\`\`\`

### Read a specific email
\`\`\`bash
ii-mail read --uid 12345
\`\`\`

### List folders
\`\`\`bash
ii-mail folders
\`\`\`

## Important Notes
- Use the \`exec\` tool to run \`ii-mail\` commands
- Always confirm with the user before sending emails
- Never send emails to addresses not explicitly approved by the user
- All commands output JSON for easy parsing
`,
  },
  "data-analysis": {
    label: "Data Analysis",
    name: "data-analysis",
    description: "Exploratory data analysis, statistics, and trend identification",
    text: `# Data Analysis Skill

## When to Use
- Exploratory data analysis (EDA) on datasets
- Computing descriptive statistics and correlations
- Identifying trends, anomalies, and patterns
- Preparing data visualizations and insights

## When NOT to Use
- Building production data pipelines (use Data Pipeline skill)
- Machine learning model training

## Instructions
1. **Profile** — examine shape, dtypes, nulls, unique counts, distributions
2. **Clean** — handle missing values, duplicates, outliers; document decisions
3. **Analyze** — compute summary stats, correlations, group-by aggregations
4. **Visualize** — recommend chart types: histograms for distributions, scatter for correlations, line for time series
5. **Insights** — highlight the top 3-5 actionable findings with supporting evidence

## Output Format
- Dataset overview table (Column | Type | Non-Null | Unique | Sample Values)
- Key statistics in markdown tables
- Insight bullets with supporting numbers
- Suggested visualizations with axis labels and chart types
`,
  },
};

interface SkillEditorProps {
  /** Existing skills (edit mode) */
  skills: SkillDefinition[];
  /** Called when skills are added, updated, or removed */
  onSkillsChange: (skills: SkillDefinition[]) => void;
  /** Called to persist a new skill via API */
  onCreateSkill?: (data: CreateSkillRequest) => Promise<SkillDefinition>;
  /** Called to update a skill via API */
  onUpdateSkill?: (skillId: string, data: Partial<SkillDefinition>) => Promise<SkillDefinition>;
  /** Called to delete a skill via API */
  onDeleteSkill?: (skillId: string) => Promise<void>;
}

export function SkillEditor({
  skills,
  onSkillsChange,
  onCreateSkill,
  onUpdateSkill,
  onDeleteSkill,
}: SkillEditorProps) {
  const [editingSkill, setEditingSkill] = useState<Partial<SkillDefinition> | null>(null);
  const [isNew, setIsNew] = useState(false);

  const startNew = () => {
    setEditingSkill({ name: "", description: "", skill_text: "", is_enabled: true });
    setIsNew(true);
  };

  const startEdit = (skill: SkillDefinition) => {
    setEditingSkill({ ...skill });
    setIsNew(false);
  };

  const applyTemplate = (key: string) => {
    const t = SKILL_TEMPLATES[key];
    if (t && editingSkill) {
      setEditingSkill({
        ...editingSkill,
        name: t.name || editingSkill.name,
        description: t.description || editingSkill.description,
        skill_text: t.text,
      });
    }
  };

  const saveSkill = async () => {
    if (!editingSkill?.name) return;

    if (isNew && onCreateSkill) {
      const created = await onCreateSkill({
        name: editingSkill.name!,
        description: editingSkill.description,
        skill_text: editingSkill.skill_text || "",
      });
      onSkillsChange([...skills, created]);
    } else if (!isNew && editingSkill.id && onUpdateSkill) {
      const updated = await onUpdateSkill(editingSkill.id, editingSkill);
      onSkillsChange(skills.map((s) => (s.id === updated.id ? updated : s)));
    } else {
      // Local-only mode (before agent is saved)
      const localSkill: SkillDefinition = {
        id: editingSkill.id || `local-${Date.now()}`,
        agent_id: "",
        name: editingSkill.name!,
        description: editingSkill.description,
        skill_text: editingSkill.skill_text || "",
        is_enabled: editingSkill.is_enabled ?? true,
        metadata: editingSkill.metadata,
        invocation_policy: editingSkill.invocation_policy,
        created_at: new Date().toISOString(),
        updated_at: new Date().toISOString(),
      };
      if (isNew) {
        onSkillsChange([...skills, localSkill]);
      } else {
        onSkillsChange(skills.map((s) => (s.id === localSkill.id ? localSkill : s)));
      }
    }

    setEditingSkill(null);
    setIsNew(false);
  };

  const removeSkill = async (skill: SkillDefinition) => {
    if (onDeleteSkill && !skill.id.startsWith("local-")) {
      await onDeleteSkill(skill.id);
    }
    onSkillsChange(skills.filter((s) => s.id !== skill.id));
  };

  const toggleEnabled = (skill: SkillDefinition) => {
    const updated = { ...skill, is_enabled: !skill.is_enabled };
    onSkillsChange(skills.map((s) => (s.id === skill.id ? updated : s)));
    if (onUpdateSkill && !skill.id.startsWith("local-")) {
      onUpdateSkill(skill.id, { is_enabled: !skill.is_enabled });
    }
  };

  return (
    <div className="space-y-3">
      <div className="flex items-center justify-between">
        <label className="block text-sm font-medium text-muted-foreground">
          Skills (Instruction Playbooks)
        </label>
        <button
          type="button"
          onClick={startNew}
          className="px-3 py-1 text-xs rounded-lg border border-border
                     text-muted-foreground hover:text-foreground hover:border-primary/50
                     hover:bg-primary/5 transition-colors"
        >
          + Add Skill
        </button>
      </div>

      {/* Skill list */}
      {skills.map((skill) => (
        <div
          key={skill.id}
          className={`flex items-center justify-between p-3 rounded-lg border text-sm
            transition-all duration-200 ${
              skill.is_enabled
                ? "border-border bg-muted/20"
                : "border-border/50 bg-muted/10 opacity-60"
            }`}
        >
          <div className="flex-1">
            <div className="font-medium text-foreground">{skill.name}</div>
            {skill.description && (
              <div className="text-xs text-muted-foreground">{skill.description}</div>
            )}
          </div>
          <div className="flex items-center gap-2">
            <button
              type="button"
              onClick={() => toggleEnabled(skill)}
              className={`w-8 h-5 rounded-full transition-colors relative
                ${skill.is_enabled ? "bg-primary" : "bg-muted-foreground/30"}`}
            >
              <span
                className={`absolute top-0.5 w-4 h-4 bg-white rounded-full transition-transform shadow-sm
                  ${skill.is_enabled ? "left-3.5" : "left-0.5"}`}
              />
            </button>
            <button
              type="button"
              onClick={() => startEdit(skill)}
              className="px-2 py-1 text-xs text-muted-foreground hover:text-foreground transition-colors"
            >
              Edit
            </button>
            <button
              type="button"
              onClick={() => removeSkill(skill)}
              className="px-2 py-1 text-xs text-destructive hover:text-destructive/80 transition-colors"
            >
              Delete
            </button>
          </div>
        </div>
      ))}

      {/* Skill editor (inline expanded form) */}
      {editingSkill && (
        <div className="p-4 rounded-lg border border-border bg-muted/20 space-y-3">
          <div className="grid grid-cols-2 gap-3">
            <div>
              <label className="block text-xs text-muted-foreground mb-1">Skill Name</label>
              <input
                value={editingSkill.name || ""}
                onChange={(e) =>
                  setEditingSkill({ ...editingSkill, name: e.target.value })
                }
                placeholder="e.g. github, banking-api"
                className="w-full px-3 py-2 rounded-lg border border-border
                           bg-muted/30 text-sm text-foreground placeholder-muted-foreground
                           focus-visible:border-ring focus-visible:ring-ring/50 focus-visible:ring-[3px] outline-none
                           transition-colors"
              />
            </div>
            <div>
              <label className="block text-xs text-muted-foreground mb-1">Description</label>
              <input
                value={editingSkill.description || ""}
                onChange={(e) =>
                  setEditingSkill({ ...editingSkill, description: e.target.value })
                }
                placeholder="Short one-line description"
                className="w-full px-3 py-2 rounded-lg border border-border
                           bg-muted/30 text-sm text-foreground placeholder-muted-foreground
                           focus-visible:border-ring focus-visible:ring-ring/50 focus-visible:ring-[3px] outline-none
                           transition-colors"
              />
            </div>
          </div>

          {/* API Key (for skills with primaryEnv) */}
          <div>
            <label className="block text-xs text-muted-foreground mb-1">
              API Key <span className="opacity-50">(optional — for skills requiring authentication)</span>
            </label>
            <div className="flex gap-2 items-center">
              <input
                type="password"
                value={(editingSkill as any)?.api_key || ""}
                onChange={(e) =>
                  setEditingSkill({ ...editingSkill, api_key: e.target.value } as any)
                }
                placeholder="sk-... or leave empty to use environment variable"
                className="flex-1 px-3 py-2 rounded-lg border border-border
                           bg-muted/30 text-sm text-foreground placeholder-muted-foreground
                           focus-visible:border-ring focus-visible:ring-ring/50 focus-visible:ring-[3px] outline-none
                           transition-colors font-mono"
              />
              <span className="text-xs text-muted-foreground/50 flex-shrink-0">
                🔒 Encrypted
              </span>
            </div>
          </div>

          {/* ── OpenClaw Skill Metadata Configuration ── */}
          <div className="grid grid-cols-2 gap-3">
            {/* Primary Env Variable */}
            <div>
              <label className="block text-xs text-muted-foreground mb-1">
                Primary Env Variable
              </label>
              <input
                value={editingSkill.metadata?.primary_env || ""}
                onChange={(e) =>
                  setEditingSkill({
                    ...editingSkill,
                    metadata: { ...(editingSkill.metadata || {}), primary_env: e.target.value },
                  })
                }
                placeholder="e.g. GITHUB_TOKEN"
                className="w-full px-3 py-2 rounded-lg border border-border
                           bg-muted/30 text-sm text-foreground placeholder-muted-foreground
                           focus-visible:border-ring focus-visible:ring-ring/50 focus-visible:ring-[3px] outline-none
                           transition-colors font-mono"
              />
            </div>
            {/* Required Binaries */}
            <div>
              <label className="block text-xs text-muted-foreground mb-1">
                Required Binaries <span className="opacity-50">(comma-separated)</span>
              </label>
              <input
                value={(editingSkill.metadata?.requires?.bins || []).join(", ")}
                onChange={(e) => {
                  const bins = e.target.value.split(",").map((b) => b.trim()).filter(Boolean);
                  setEditingSkill({
                    ...editingSkill,
                    metadata: {
                      ...(editingSkill.metadata || {}),
                      requires: { ...(editingSkill.metadata?.requires || {}), bins },
                    },
                  });
                }}
                placeholder="e.g. gh, git, jq"
                className="w-full px-3 py-2 rounded-lg border border-border
                           bg-muted/30 text-sm text-foreground placeholder-muted-foreground
                           focus-visible:border-ring focus-visible:ring-ring/50 focus-visible:ring-[3px] outline-none
                           transition-colors font-mono"
              />
            </div>
          </div>

          {/* Invocation Policy + OS */}
          <div className="flex flex-wrap gap-4 items-center">
            <label className="flex items-center gap-2 text-xs text-muted-foreground cursor-pointer">
              <input
                type="checkbox"
                checked={editingSkill.invocation_policy?.user_invocable !== false}
                onChange={(e) =>
                  setEditingSkill({
                    ...editingSkill,
                    invocation_policy: {
                      ...(editingSkill.invocation_policy || {}),
                      user_invocable: e.target.checked,
                    },
                  })
                }
                className="rounded border-border"
              />
              User can invoke (/slash)
            </label>
            <label className="flex items-center gap-2 text-xs text-muted-foreground cursor-pointer">
              <input
                type="checkbox"
                checked={editingSkill.invocation_policy?.disable_model_invocation === true}
                onChange={(e) =>
                  setEditingSkill({
                    ...editingSkill,
                    invocation_policy: {
                      ...(editingSkill.invocation_policy || {}),
                      disable_model_invocation: e.target.checked,
                    },
                  })
                }
                className="rounded border-border"
              />
              Disable model invocation (slash-only)
            </label>
            <div className="flex items-center gap-2 text-xs text-muted-foreground">
              <span>OS:</span>
              {["darwin", "linux", "windows"].map((os) => (
                <label key={os} className="flex items-center gap-1 cursor-pointer">
                  <input
                    type="checkbox"
                    checked={(editingSkill.metadata?.os || []).includes(os)}
                    onChange={(e) => {
                      const current = editingSkill.metadata?.os || [];
                      const next = e.target.checked
                        ? [...current, os]
                        : current.filter((o: string) => o !== os);
                      setEditingSkill({
                        ...editingSkill,
                        metadata: { ...(editingSkill.metadata || {}), os: next },
                      });
                    }}
                    className="rounded border-border"
                  />
                  {os === "darwin" ? "macOS" : os === "linux" ? "Linux" : "Windows"}
                </label>
              ))}
            </div>
          </div>

          {/* Command Dispatch Config */}
          <div className="grid grid-cols-3 gap-3">
            <div>
              <label className="block text-xs text-muted-foreground mb-1">Command Dispatch</label>
              <select
                value={editingSkill.invocation_policy?.command_dispatch || ""}
                onChange={(e) =>
                  setEditingSkill({
                    ...editingSkill,
                    invocation_policy: {
                      ...(editingSkill.invocation_policy || {}),
                      command_dispatch: e.target.value || undefined,
                    },
                  })
                }
                className="w-full px-3 py-2 rounded-lg border border-border
                           bg-muted/30 text-sm text-foreground
                           focus-visible:border-ring focus-visible:ring-ring/50 focus-visible:ring-[3px] outline-none transition-colors"
              >
                <option value="">None (LLM reads skill)</option>
                <option value="tool">Direct Tool Dispatch ⚡</option>
              </select>
            </div>
            {editingSkill.invocation_policy?.command_dispatch === "tool" && (
              <>
                <div>
                  <label className="block text-xs text-muted-foreground mb-1">Target Tool</label>
                  <input
                    value={editingSkill.invocation_policy?.command_tool || ""}
                    onChange={(e) =>
                      setEditingSkill({
                        ...editingSkill,
                        invocation_policy: {
                          ...(editingSkill.invocation_policy || {}),
                          command_tool: e.target.value,
                        },
                      })
                    }
                    placeholder="e.g. web_search"
                    className="w-full px-3 py-2 rounded-lg border border-border
                               bg-muted/30 text-sm text-foreground placeholder-muted-foreground
                               focus-visible:border-ring focus-visible:ring-ring/50 focus-visible:ring-[3px] outline-none
                               transition-colors font-mono"
                  />
                </div>
                <div>
                  <label className="block text-xs text-muted-foreground mb-1">Arg Mode</label>
                  <select
                    value={editingSkill.invocation_policy?.command_arg_mode || "raw"}
                    onChange={(e) =>
                      setEditingSkill({
                        ...editingSkill,
                        invocation_policy: {
                          ...(editingSkill.invocation_policy || {}),
                          command_arg_mode: e.target.value,
                        },
                      })
                    }
                    className="w-full px-3 py-2 rounded-lg border border-border
                               bg-muted/30 text-sm text-foreground
                               focus-visible:border-ring focus-visible:ring-ring/50 focus-visible:ring-[3px] outline-none transition-colors"
                  >
                    <option value="raw">Raw (text → first param)</option>
                    <option value="json">JSON (structured args)</option>
                  </select>
                </div>
              </>
            )}
          </div>

          {/* Template buttons */}
          <div className="flex gap-2 flex-wrap">
            <span className="text-xs text-muted-foreground/70">Template:</span>
            {Object.entries(SKILL_TEMPLATES).map(([key, { label }]) => (
              <button
                key={key}
                type="button"
                onClick={() => applyTemplate(key)}
                className="px-2 py-0.5 text-xs rounded-full border border-border
                           text-muted-foreground hover:text-foreground hover:border-primary/50
                           hover:bg-primary/5 transition-colors"
              >
                {label}
              </button>
            ))}
          </div>

          {/* Markdown textarea */}
          <div>
            <label className="block text-xs text-muted-foreground mb-1">
              Instructions (Markdown)
            </label>
            <textarea
              value={editingSkill.skill_text || ""}
              onChange={(e) =>
                setEditingSkill({ ...editingSkill, skill_text: e.target.value })
              }
              rows={10}
              placeholder="# Skill Name\n\n## When to Use\n..."
              className="w-full rounded-lg border border-border bg-muted/30
                         text-foreground placeholder-muted-foreground p-3 text-sm
                         font-mono focus-visible:border-ring focus-visible:ring-ring/50 focus-visible:ring-[3px] outline-none
                         resize-y transition-colors"
            />
          </div>

          {/* Actions */}
          <div className="flex justify-between">
            <button
              type="button"
              onClick={() => {
                setEditingSkill(null);
                setIsNew(false);
              }}
              className="px-4 py-2 text-sm text-muted-foreground hover:text-foreground transition-colors"
            >
              Cancel
            </button>
            <button
              type="button"
              onClick={saveSkill}
              disabled={!editingSkill.name}
              className="px-4 py-2 text-sm rounded-lg bg-primary text-primary-foreground
                         hover:bg-primary/90 disabled:opacity-40 disabled:cursor-not-allowed
                         transition-colors shadow-lg shadow-primary/20"
            >
              {isNew ? "Add Skill" : "Save Changes"}
            </button>
          </div>
        </div>
      )}
    </div>
  );
}

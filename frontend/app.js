let currentPRNumber = null;
let currentRepoSlug = null;

document.addEventListener('DOMContentLoaded', () => {
    const repoInput = document.getElementById('repoInput');
    const loadBtn = document.getElementById('loadBtn');
    const infoBtn = document.getElementById('infoBtn');
    const closeInfoBtn = document.getElementById('closeInfoBtn');
    const infoModal = document.getElementById('infoModal');
    const addRepoBtn = document.getElementById('addRepoBtn');
    const addRepoModal = document.getElementById('addRepoModal');
    const closeAddRepoBtn = document.getElementById('closeAddRepoBtn');
    const confirmAddRepoBtn = document.getElementById('confirmAddRepoBtn');
    const newRepoInput = document.getElementById('newRepoInput');
    const addRepoStatus = document.getElementById('addRepoStatus');
    
    const resetBtn = document.getElementById('resetBtn');
    
    loadBtn.addEventListener('click', () => loadDashboard(repoInput.value));
    repoInput.addEventListener('keypress', (e) => {
        if (e.key === 'Enter') loadDashboard(repoInput.value);
    });

    resetBtn.addEventListener('click', async () => {
        if (!confirm("Are you sure you want to completely wipe all MergeMind memory and PR logs? This cannot be undone.")) return;
        
        const originalText = resetBtn.innerHTML;
        resetBtn.innerHTML = '⏳ Wiping...';
        resetBtn.disabled = true;
        
        try {
            await fetch('/api/reset', { method: 'POST' });
            alert("Memory completely wiped! Refreshing dashboard.");
            window.location.reload();
        } catch (e) {
            alert("Failed to wipe memory: " + e);
            resetBtn.innerHTML = originalText;
            resetBtn.disabled = false;
        }
    });

    // Info Modal
    infoBtn.addEventListener('click', () => infoModal.classList.add('open'));
    closeInfoBtn.addEventListener('click', () => infoModal.classList.remove('open'));

    // Add Repo Modal
    addRepoBtn.addEventListener('click', () => {
        addRepoStatus.textContent = '';
        newRepoInput.value = '';
        addRepoModal.classList.add('open');
        newRepoInput.focus();
    });
    closeAddRepoBtn.addEventListener('click', () => addRepoModal.classList.remove('open'));
    
    confirmAddRepoBtn.addEventListener('click', async () => {
        const slug = newRepoInput.value.trim();
        if (!slug || !slug.includes('/')) {
            addRepoStatus.textContent = '❌ Please enter a valid slug like owner/repo';
            addRepoStatus.style.color = 'var(--danger)';
            return;
        }
        
        confirmAddRepoBtn.disabled = true;
        confirmAddRepoBtn.textContent = '⏳ Adding & Ingesting...';
        addRepoStatus.textContent = 'Validating repo and ingesting history into memory. This may take a minute...';
        addRepoStatus.style.color = 'var(--text-muted)';
        
        try {
            const res = await fetch('/api/repos', {
                method: 'POST',
                headers: { 'Content-Type': 'application/json' },
                body: JSON.stringify({ slug })
            });
            const data = await res.json();
            
            if (!res.ok) {
                addRepoStatus.textContent = `❌ Error: ${data.detail || 'Failed to add repo'}`;
                addRepoStatus.style.color = 'var(--danger)';
            } else if (data.status === 'already_watching') {
                addRepoStatus.textContent = `ℹ️ Already watching ${slug}. Loading dashboard...`;
                addRepoStatus.style.color = 'var(--warning)';
                setTimeout(() => {
                    addRepoModal.classList.remove('open');
                    repoInput.value = slug;
                    loadDashboard(slug);
                }, 1500);
            } else {
                addRepoStatus.textContent = `✅ ${slug} added and ingested! Loading dashboard...`;
                addRepoStatus.style.color = 'var(--success)';
                setTimeout(() => {
                    addRepoModal.classList.remove('open');
                    repoInput.value = slug;
                    loadDashboard(slug);
                    loadWatchedRepos();
                }, 1500);
            }
        } catch (e) {
            addRepoStatus.textContent = `❌ Network error: ${e}`;
            addRepoStatus.style.color = 'var(--danger)';
        } finally {
            confirmAddRepoBtn.disabled = false;
            confirmAddRepoBtn.textContent = '➕ Add & Ingest';
        }
    });

    // Chat Drawer
    const chatInput = document.getElementById('chatInput');
    const sendChatBtn = document.getElementById('sendChatBtn');
    const closeChatBtn = document.getElementById('closeChatBtn');
    const chatDrawer = document.getElementById('chatDrawer');
    
    closeChatBtn.addEventListener('click', () => {
        chatDrawer.classList.remove('open');
        currentPRNumber = null;
    });

    sendChatBtn.addEventListener('click', () => sendChatMessage());
    chatInput.addEventListener('keypress', (e) => {
        if (e.key === 'Enter') sendChatMessage();
    });

    // Initial: load watched repos list and auto-load the first one
    loadWatchedRepos();
});

async function loadWatchedRepos() {
    try {
        const res = await fetch('/api/repos');
        const data = await res.json();
        const repos = data.repos || [];
        const banner = document.getElementById('repoListBanner');
        const cards = document.getElementById('repoListCards');
        
        if (repos.length === 0) {
            banner.style.display = 'block';
            cards.innerHTML = '<p style="color:var(--text-muted); font-size:0.9rem;">No repos watched yet. Click ➕ Add Repo to get started.</p>';
            return;
        }
        
        banner.style.display = 'block';
        cards.innerHTML = repos.map(r => `
            <div class="repo-chip" onclick="selectRepo('${r.slug}')">
                <span class="repo-chip-icon">📦</span>
                <span class="repo-chip-name">${r.slug}</span>
                <span class="repo-chip-status ${r.enabled ? 'active' : 'inactive'}">${r.enabled ? 'Watching' : 'Paused'}</span>
                <button class="repo-chip-remove" onclick="removeRepo(event, '${r.slug}')" title="Stop watching">✕</button>
            </div>
        `).join('');

        // Auto-load the first repo if nothing is loaded yet
        const repoInput = document.getElementById('repoInput');
        if (!repoInput.value && repos.length > 0) {
            selectRepo(repos[0].slug);
        }
    } catch (e) {
        console.error('Failed to load watched repos:', e);
    }
}

function selectRepo(slug) {
    const repoInput = document.getElementById('repoInput');
    repoInput.value = slug;
    loadDashboard(slug);
    // Highlight the selected chip
    document.querySelectorAll('.repo-chip').forEach(c => c.classList.remove('selected'));
    document.querySelectorAll('.repo-chip').forEach(c => {
        if (c.querySelector('.repo-chip-name').textContent === slug) c.classList.add('selected');
    });
}

async function removeRepo(event, slug) {
    event.stopPropagation();
    if (!confirm(`Stop watching ${slug}? This does not wipe its memory.`)) return;
    try {
        await fetch(`/api/repos/${encodeURIComponent(slug)}`, { method: 'DELETE' });
        loadWatchedRepos();
    } catch (e) {
        alert('Failed to remove repo: ' + e);
    }
}



async function loadDashboard(repoSlug) {
    if (!repoSlug) return;
    
    // Clear current state
    document.getElementById('healthScore').querySelector('.score-value').textContent = '...';
    document.getElementById('rulesCount').textContent = '...';
    document.getElementById('violationsCount').textContent = '...';
    document.getElementById('memoryCards').innerHTML = '<div class="empty-state">Loading...</div>';
    document.getElementById('prFeedContainer').innerHTML = '<div class="empty-state">Loading...</div>';

    try {
        const [healthRes, memoryRes, prsRes] = await Promise.all([
            fetch(`/api/health/${encodeURIComponent(repoSlug)}`),
            fetch(`/api/memory/${encodeURIComponent(repoSlug)}`),
            fetch(`/api/prs/${encodeURIComponent(repoSlug)}`)
        ]);

        const health = await healthRes.json();
        const memory = await memoryRes.json();
        const prData = await prsRes.json();

        renderHealth(health);
        renderMemory(memory.memory);
        renderPRFeed(prData.prs);

    } catch (error) {
        console.error('Error loading dashboard:', error);
        alert('Failed to load dashboard data. Is the backend running?');
    }
}

function renderHealth(health) {
    const scoreEl = document.getElementById('healthScore').querySelector('.score-value');
    scoreEl.textContent = health.health_score;
    
    if (health.health_score < 40) scoreEl.style.color = 'var(--danger)';
    else if (health.health_score < 70) scoreEl.style.color = 'var(--warning)';
    else scoreEl.style.color = 'var(--success)';

    document.getElementById('rulesCount').textContent = health.rules_count;
    document.getElementById('violationsCount').textContent = health.violations_caught;
}

function renderMemory(memoryItems) {
    const container = document.getElementById('memoryCards');
    container.innerHTML = '';

    if (!memoryItems || memoryItems.length === 0) {
        container.innerHTML = '<div class="empty-state">No memory loaded for this repository.</div>';
        return;
    }

    memoryItems.forEach(item => {
        const card = document.createElement('div');
        card.className = 'memory-card';
        
        const badge = document.createElement('span');
        badge.className = `badge ${item.confidence.toLowerCase()}`;
        badge.textContent = item.confidence.toUpperCase() + ' CONFIDENCE';
        
        const text = document.createElement('div');
        text.className = 'memory-text';
        text.textContent = item.text;
        
        card.appendChild(badge);
        card.appendChild(text);
        container.appendChild(card);
    });
}

function renderPRFeed(prs) {
    const container = document.getElementById('prFeedContainer');
    container.innerHTML = '';

    if (!prs || prs.length === 0) {
        container.innerHTML = '<div class="empty-state">No PRs found.</div>';
        return;
    }

    // Deduplicate: Keep only the most recent session for each PR
    const uniquePrsMap = new Map();
    prs.forEach(pr => {
        if (!uniquePrsMap.has(pr.pr_number)) {
            uniquePrsMap.set(pr.pr_number, pr);
        }
    });
    const uniquePrs = Array.from(uniquePrsMap.values());

    uniquePrs.forEach(pr => {
        const card = document.createElement('div');
        card.className = 'pr-card';
        
        const date = new Date(pr.timestamp).toLocaleString();
        const badgeClass = pr.status.toLowerCase();
        
        let violationHtml = '';
        let chatBtnHtml = '';
        if (pr.violation) {
            violationHtml = `<div class="memory-text" style="margin-top: 0.5rem"><strong>Rule:</strong> ${pr.violation.rule}</div>`;
            chatBtnHtml = `<button class="chat-pr-btn" onclick="openChatForPR(${pr.pr_number})">Chat about this violation</button>`;
        }

        const repoSlug = document.getElementById('repoInput').value;

        card.innerHTML = `
            <div class="pr-card-header">
                <div>
                    <div class="pr-card-title">PR #${pr.pr_number}: ${pr.pr_title || 'Update'}</div>
                    <div class="pr-card-meta">${date}</div>
                </div>
                <span class="badge ${badgeClass}">${pr.status}</span>
            </div>
            ${violationHtml}
            <div style="display:flex; gap:0.5rem; margin-top:0.5rem; flex-wrap:wrap;">
                ${chatBtnHtml}
                <button class="chat-pr-btn" style="background:rgba(99,102,241,0.15); color:#a5b4fc;" onclick="analyzePR('${repoSlug}', ${pr.pr_number}, this)">🔄 Re-analyze</button>
            </div>
        `;
        
        container.appendChild(card);
    });
}

async function analyzePR(repoSlug, prNumber, btn) {
    const original = btn.textContent;
    btn.textContent = '⏳ Analyzing...';
    btn.disabled = true;
    try {
        const res = await fetch('/api/analyze', {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({ repo_slug: repoSlug, pr_number: prNumber })
        });
        const data = await res.json();
        btn.textContent = '✅ Started! Refreshing in 15s...';
        setTimeout(() => loadDashboard(repoSlug), 15000);
    } catch (e) {
        btn.textContent = '❌ Failed';
        btn.disabled = false;
        setTimeout(() => { btn.textContent = original; btn.disabled = false; }, 3000);
    }
}



function openChatForPR(prNumber) {
    currentPRNumber = prNumber;
    const chatTitle = document.getElementById('chatTitle');
    const chatDrawer = document.getElementById('chatDrawer');
    const history = document.getElementById('chatHistory');
    
    chatTitle.textContent = `Chat with PR #${prNumber}`;
    history.innerHTML = `
        <div class="chat-message bot">
            Hi! I'm your MergeMind Violation Explainer for PR #${prNumber}. What do you need to know about the flagged issue?
        </div>
    `;
    chatDrawer.classList.add('open');
}

async function sendChatMessage() {
    if (!currentPRNumber) return;
    const input = document.getElementById('chatInput');
    const message = input.value.trim();
    if (!message) return;
    
    const repoSlug = document.getElementById('repoInput').value;

    // Clear input
    input.value = '';

    const history = document.getElementById('chatHistory');
    
    // Add user message
    const userMsg = document.createElement('div');
    userMsg.className = 'chat-message user';
    userMsg.textContent = message;
    history.appendChild(userMsg);
    history.scrollTop = history.scrollHeight;

    // Add loading bot message
    const botMsg = document.createElement('div');
    botMsg.className = 'chat-message bot';
    botMsg.textContent = 'Thinking...';
    history.appendChild(botMsg);
    history.scrollTop = history.scrollHeight;

    try {
        const response = await fetch('/api/chat/pr', {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({ repo_slug: repoSlug, pr_number: currentPRNumber, message: message })
        });
        
        const data = await response.json();
        
        // Use marked to parse markdown if available, else plain text
        if (typeof marked !== 'undefined') {
            botMsg.innerHTML = marked.parse(data.reply);
        } else {
            botMsg.textContent = data.reply;
        }
    } catch (e) {
        botMsg.textContent = "Error: Failed to connect to MergeMind.";
    }
    history.scrollTop = history.scrollHeight;
}

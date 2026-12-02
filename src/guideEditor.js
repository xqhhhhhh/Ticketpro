import guideNames from './data/tutorials/guide-index.json';
import archiveDates from './data/tutorials/archive-dates.json';

export const guides = Object.entries(guideNames).map(([slug, name]) => ({ slug, name }));
export const guideName = (slug) => Object.hasOwn(guideNames, slug) ? guideNames[slug] : '';
const publicGuideOrigin = 'https://shop.nexuschat.top';
const legacyGuideOrigin = 'https://ticket-pro-website.vercel.app';
export const publicGuideUrl = (slug) => `${publicGuideOrigin}/help${slug ? '/' + encodeURIComponent(slug) : ''}`;
const seedImports = import.meta.glob('./data/tutorials/*.html', { query: '?raw', import: 'default' });
export const readGuideSeed = (slug) => seedImports[`./data/tutorials/${slug}.html`]?.();

const base = `${(import.meta.env.VITE_COMMERCE_API || '').replace(/\/$/, '')}/commerce/api`;
const guidePath = (slug) => `/admin/guides/${encodeURIComponent(slug)}`;
export const publicImageUrl = (slug, id) => `${base}/help/${encodeURIComponent(slug)}/images/${encodeURIComponent(id)}`;
export const publicArchiveUrl = (slug, id) => `${base}/help/${encodeURIComponent(slug)}/archives/${encodeURIComponent(id)}`;
export const archiveLimit = 250 * 1024 * 1024;
export const managedArchiveSelector = 'a[data-guide-archive]';
const imageSelector = 'img[data-guide-image]';
const videoSelector = 'video[data-guide-video]';
const videoId = /^[a-f0-9]{64}$/;
const videoOrigin = 'https://videos.nexuschat.top';
const archiveUrl = /^https:\/\/videos\.nexuschat\.top\/downloads\/([a-f0-9]{64})\.zip$/;
const legacyTicketlinkArchive = `${videoOrigin}/downloads/d5cde0ade94392f1da0d887b50c7d5530029e28859fa8f6ddc790a6beef7db18.zip`;

const errors = {
  unauthorized: '教程后台密码错误，请重试。',
  guide_login_limited: '尝试次数过多，请 10 分钟后重试。',
  guide_too_large: '内容超过大小限制。单张图片最多 5 MB。',
  request_too_large: '内容超过大小限制。单张图片最多 5 MB。',
  guide_invalid_image: '请选择静态 PNG、JPG 或 WebP 图片。',
  guide_revision_conflict: '另一处已保存新草稿。请先复制你的修改，再刷新页面获取最新草稿。',
  guide_missing_image: '无法读取图片，请重新插入。',
  guide_empty_document: '请填写教程正文后再保存。',
  guide_image_quota: '教程图片空间已满。',
  guide_invalid_archive: '无法读取 ZIP，请检查文件后重新选择。',
  guide_missing_archive: '找不到压缩包，请重新上传。',
  guide_archives_unavailable: '压缩包存储暂时无法访问，请稍后重试。',
  guide_archive_date_required: '请填写压缩包日期。',
};

async function request(path, { key, body, signal, image = false } = {}) {
  const upload = body instanceof Blob;
  const headers = key ? { Authorization: `Bearer ${key}` } : {};
  if (body) headers['Content-Type'] = upload ? 'application/octet-stream' : 'application/json';
  const timeout = AbortSignal.timeout(upload ? 45000 : 15000);
  const response = await fetch(base + path, {
    method: body ? 'POST' : 'GET',
    headers,
    body: upload || !body ? body : JSON.stringify(body),
    signal: signal ? AbortSignal.any([signal, timeout]) : timeout,
    cache: 'no-store',
  });
  if (!response.ok) {
    const payload = await response.json().catch(() => null);
    const error = new Error(errors[payload?.detail] || (response.status === 413 ? errors.request_too_large : '操作未完成，请稍后重试。'));
    error.status = response.status;
    throw error;
  }
  return image ? response.blob() : response.json();
}

export const readPublishedGuide = (slug, signal) => request(`/help/${encodeURIComponent(slug)}`, { signal });
export const readGuideIndex = (key) => request('/admin/guides', { key });
export const readGuideDraft = (slug, key) => request(guidePath(slug), { key });
export const saveGuideDraft = (slug, key, revision, html) => request(guidePath(slug) + '/draft', { key, body: { revision, html } });
export const publishGuide = (slug, key, revision) => request(guidePath(slug) + '/publish', { key, body: { revision } });
export const uploadGuideImage = (slug, key, file) => request(guidePath(slug) + '/images', { key, body: file });
export const readDraftImage = (slug, key, id, signal) =>
  request(`${guidePath(slug)}/images/${encodeURIComponent(id)}`, { key, signal, image: true });
export const readDraftArchive = (slug, key, id) =>
  request(`${guidePath(slug)}/archives/${encodeURIComponent(id)}`, { key });

export async function uploadGuideArchive(slug, key, file) {
  const path = `${guidePath(slug)}/archives`;
  const { id, url, headers } = await request(path, { key, body: { filename: file.name, size: file.size } });
  let response;
  try {
    response = await fetch(url, {
      method: 'PUT', headers, body: file, credentials: 'omit', signal: AbortSignal.timeout(900000),
    });
  } catch {
    throw new Error('ZIP 上传中断，请检查网络后重试。');
  }
  if (!response.ok) throw new Error('ZIP 上传失败，请重试。');
  return request(`${path}/${id}/complete`, { key, body: {} });
}

function fragment(html) {
  const template = document.createElement('template');
  template.innerHTML = html;
  return template;
}

function getSections(template) {
  const ids = new Set();
  return [...template.content.querySelectorAll('h2,h3,h4,h5')].flatMap((heading, index) => {
    const title = heading.textContent.trim();
    if (!title) return [];
    const proposedId = heading.id || `guide-section-${index + 1}`;
    let id = proposedId;
    let suffix = 1;
    while (ids.has(id)) id = `${proposedId}-${suffix++}`;
    ids.add(id);
    heading.id = id;
    return [[id, title, Number(heading.tagName[1]) - 2]];
  });
}

function annotateGuideResources(content) {
  for (const link of content.querySelectorAll('a[href], ' + managedArchiveSelector)) {
    const archive = (link.getAttribute('href') || '').match(archiveUrl);
    const recordedDate = (link.dataset.guideArchive || archive) && link.dataset.guideArchiveDate;
    const value = recordedDate || (archive && archiveDates[archive[1]]);
    if (!value) continue;
    const date = document.createElement('time');
    date.dateTime = value;
    date.textContent = value;
    link.after(recordedDate ? '（压缩包日期 ' : '（包内文件日期 ', date, '）');
  }
}

export function guideArchiveLinks(container) {
  return [...container.querySelectorAll('a')].filter(link =>
    link.matches(managedArchiveSelector) || /\.zip(?:[?#]|$)/i.test(link.getAttribute('href') || ''));
}

export function renderGuide(html, imageUrl, { showArchiveDates = false, archiveHref } = {}) {
  const template = fragment(html);
  for (const link of template.content.querySelectorAll(`a[href^="${legacyGuideOrigin}/help"]`)) {
    const path = link.getAttribute('href').slice(legacyGuideOrigin.length);
    if (/^\/help(?:[/?#]|$)/.test(path)) link.setAttribute('href', publicGuideOrigin + path);
  }
  // Saved drafts from before package management can still contain the old fixed date.
  const version = template.content.querySelector(`blockquote > p > a[href="${legacyTicketlinkArchive}"]`)
    ?.parentElement.previousElementSibling;
  if (version?.matches('p') && version.textContent.trim() === '版本：20261123') version.remove();
  const sections = getSections(template);
  for (const image of template.content.querySelectorAll(imageSelector)) {
    const src = imageUrl(image.dataset.guideImage);
    if (src) image.src = src;
    else image.removeAttribute('src');
  }
  for (const video of template.content.querySelectorAll(videoSelector)) {
    const id = video.dataset.guideVideo;
    if (!videoId.test(id)) {
      video.remove();
      continue;
    }
    video.controls = true;
    video.preload = 'none';
    video.setAttribute('playsinline', '');
    video.src = `${videoOrigin}/${id}.mp4`;
  }
  for (const link of template.content.querySelectorAll(managedArchiveSelector)) {
    const href = archiveHref?.(link.dataset.guideArchive);
    if (href) link.setAttribute('href', href);
    else link.removeAttribute('href');
  }
  if (showArchiveDates) annotateGuideResources(template.content);
  return { html: template.innerHTML, sections };
}

export function draftImageIds(html) {
  return new Set([...fragment(html).content.querySelectorAll(imageSelector)].map(image => image.dataset.guideImage));
}

export function serializeDraft(html) {
  const template = fragment(html);
  getSections(template);
  for (const image of template.content.querySelectorAll(imageSelector)) image.removeAttribute('src');
  for (const link of template.content.querySelectorAll(managedArchiveSelector)) link.removeAttribute('href');
  for (const video of template.content.querySelectorAll(videoSelector)) {
    for (const attribute of ['src', 'controls', 'preload', 'playsinline']) video.removeAttribute(attribute);
  }
  return template.innerHTML;
}

const imageDialog = document.querySelector('#image-dialog');
const expandedImage = document.querySelector('#expanded-image');
let viewerScale = 1; let viewerX = 0; let viewerY = 0;
let touchStart = null; let pinchDistance = 0; let pinchScale = 1; let swipeDistance = 0;
function updateViewer() {
  const viewer = expandedImage.parentElement;
  const maxX = Math.max(0, (expandedImage.offsetWidth * viewerScale - viewer.clientWidth) / 2);
  const maxY = Math.max(0, (expandedImage.offsetHeight * viewerScale - viewer.clientHeight) / 2);
  viewerX = Math.max(-maxX, Math.min(maxX, viewerX));
  viewerY = Math.max(-maxY, Math.min(maxY, viewerY));
  viewer.dataset.zoomed = String(viewerScale > 1);
  expandedImage.style.transform = `translate(${viewerX}px, ${viewerY}px) scale(${viewerScale})`; }
let lastReceiptView = null;
let imageReceiptSource = null;
let imageTrigger = null;
function openImage(source, description, receiptTrigger = null) {
  imageTrigger = receiptTrigger;
  imageReceiptSource = receiptTrigger ? source : null;
  const previous = receiptTrigger && lastReceiptView?.source === source ? lastReceiptView : null;
  expandedImage.src = source; expandedImage.alt = description;
  viewerScale = previous?.scale ?? 1;
  viewerX = previous?.x ?? 0;
  viewerY = previous?.y ?? 0;
  swipeDistance = 0;
  touchStart = null;
  pinchDistance = 0;
  imageDialog.showModal();
  if (expandedImage.complete) updateViewer();
}
expandedImage.addEventListener('load', updateViewer);
imageDialog.addEventListener('close', () => {
  if (imageReceiptSource) lastReceiptView = {source: imageReceiptSource, scale: viewerScale, x: viewerX, y: viewerY};
  imageTrigger?.focus({preventScroll: true});
  imageTrigger = null;
});
function openReceiptImage(trigger) {
  openImage(document.querySelector('#receipt-image').src, 'Enlarged receipt', trigger);
}
function touchDistance(touches) { return Math.hypot(touches[0].clientX - touches[1].clientX, touches[0].clientY - touches[1].clientY); }
for (const selector of ['#receipt-image-button', '#receipt-photo-shortcut']) {
  document.querySelector(selector).addEventListener('click', event => openReceiptImage(event.currentTarget));
}
document.querySelector('#groceries-image-button').addEventListener('click', () => openImage(document.querySelector('#groceries-image').src, 'Enlarged groceries'));
document.querySelector('#close-image').addEventListener('click', () => imageDialog.close());
imageDialog.addEventListener('click', event => { if (event.target === imageDialog) imageDialog.close(); });
imageDialog.addEventListener('touchstart', event => {
  if (event.touches.length === 2) { pinchDistance = touchDistance(event.touches); pinchScale = viewerScale; touchStart = null; }
  else if (event.touches.length === 1) { touchStart = {x: event.touches[0].clientX, y: event.touches[0].clientY, offsetX: viewerX, offsetY: viewerY}; swipeDistance = 0; }
}, {passive: true});
imageDialog.addEventListener('touchmove', event => {
  if (event.touches.length === 2 && pinchDistance) { event.preventDefault(); viewerScale = Math.max(1, Math.min(4, pinchScale * touchDistance(event.touches) / pinchDistance)); if (viewerScale === 1) { viewerX = 0; viewerY = 0; } updateViewer(); return; }
  if (event.touches.length !== 1 || !touchStart) return;
  const dx = event.touches[0].clientX - touchStart.x; const dy = event.touches[0].clientY - touchStart.y;
  if (viewerScale > 1) { event.preventDefault(); viewerX = touchStart.offsetX + dx; viewerY = touchStart.offsetY + dy; updateViewer(); }
  else if (dy > 0 && Math.abs(dx) < 90) { event.preventDefault(); swipeDistance = dy; expandedImage.style.transform = `translateY(${Math.min(dy, 150)}px)`; }
}, {passive: false});
imageDialog.addEventListener('touchend', event => {
  if (event.touches.length) return;
  if (viewerScale === 1 && swipeDistance > 110) imageDialog.close();
  else updateViewer();
  swipeDistance = 0; touchStart = null; pinchDistance = 0;
});
const imageViewer = document.querySelector('#image-viewer');
function scaleViewer(scale) {
  viewerScale = Math.max(1, Math.min(4, scale));
  if (viewerScale === 1) { viewerX = 0; viewerY = 0; }
  updateViewer();
}
imageViewer.addEventListener('wheel', event => {
  event.preventDefault();
  scaleViewer(viewerScale * Math.exp(-event.deltaY * 0.002));
}, {passive: false});
let mousePan = null;
imageViewer.addEventListener('pointerdown', event => {
  if (event.pointerType !== 'mouse' || event.button || viewerScale === 1) return;
  mousePan = {x: event.clientX - viewerX, y: event.clientY - viewerY};
  imageViewer.setPointerCapture(event.pointerId);
});
imageViewer.addEventListener('pointermove', event => {
  if (!mousePan) return;
  viewerX = event.clientX - mousePan.x;
  viewerY = event.clientY - mousePan.y;
  updateViewer();
});
imageViewer.addEventListener('lostpointercapture', () => { mousePan = null; });
expandedImage.addEventListener('dblclick', () => scaleViewer(viewerScale === 1 ? 1.75 : 1));
imageDialog.addEventListener('keydown', event => {
  if (event.key === '+' || event.key === '=') scaleViewer(viewerScale * 1.25);
  if (event.key === '-') scaleViewer(viewerScale / 1.25);
});

export {imageDialog, openImage};

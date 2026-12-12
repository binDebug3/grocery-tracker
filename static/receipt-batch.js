async function uploadReceiptBatchEntries(entries, onChange, {maxPhotoSize, readFile, request}) {
  for (const entry of entries) {
    entry.state = 'uploading';
    onChange(entry);
    try {
      if (entry.file.size > maxPhotoSize) throw new Error('Image is over 15 MB.');
      const payload = {receipt_image: await readFile(entry.file)};
      const receipt = await request('/api/receipts', {method: 'POST', body: JSON.stringify(payload)});
      Object.assign(entry, {state: 'new', id: receipt.id, warning: receipt.warning});
    } catch (error) {
      if (error.details?.code === 'duplicate_photo' && error.details.receipt_id) {
        Object.assign(entry, {state: 'duplicate', id: error.details.receipt_id, warning: ''});
      } else {
        Object.assign(entry, {state: 'failed', warning: error.message});
      }
    }
    onChange(entry);
  }
}

export async function runReceiptBatch(entries, openFirst, {
  maxPhotoSize, readFile, request, getPage, getReviewVersion, isDialogOpen,
  controls, setUploading, renderReceiptBatch, openReceipt, refreshLists,
}) {
  const origin = getPage();
  const reviewVersion = getReviewVersion();
  setUploading(true);
  for (const control of controls) control.disabled = true;
  let opened = false;
  try {
    await uploadReceiptBatchEntries(entries, entry => {
      renderReceiptBatch();
      if (openFirst && !opened && entry.state === 'new' && getPage() === origin
          && getReviewVersion() === reviewVersion && !isDialogOpen()) {
        opened = true;
        void openReceipt(entry.id);
      }
    }, {maxPhotoSize, readFile, request});
  } finally {
    setUploading(false);
    for (const control of controls) control.disabled = false;
    renderReceiptBatch();
    refreshLists();
  }
}

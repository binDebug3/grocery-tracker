export async function requestJson(path, options, trackerId) {
  if (!path.startsWith('/api/trackers') && trackerId) {
    const separator = path.includes('?') ? '&' : '?';
    path += `${separator}tracker=${encodeURIComponent(trackerId)}`;
  }
  const response = await fetch(path, {headers: {'Content-Type': 'application/json'}, ...options});
  let result;
  try {
    result = await response.json();
  } catch {
    if (response.status === 502 || response.status === 504) {
      throw new Error(`The proxy could not get a response from Grocery Tracker (HTTP ${response.status}). Try again.`);
    }
    if (!response.ok) throw new Error(`Grocery Tracker request failed (HTTP ${response.status}).`);
    throw new Error('Grocery Tracker returned an unexpected response. Reload the page and try again.');
  }
  if (!response.ok) {
    const error = new Error(result.error || `Request failed (${response.status})`);
    error.details = result;
    throw error;
  }
  return result;
}

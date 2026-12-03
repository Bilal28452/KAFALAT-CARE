document.addEventListener('DOMContentLoaded', function () {
  const panel = document.getElementById('staff-attendance-scanner');
  if (!panel) return;

  const video = document.getElementById('staff-attendance-video');
  const startButton = document.getElementById('staff-attendance-start');
  const stopButton = document.getElementById('staff-attendance-stop');
  const status = document.getElementById('staff-attendance-scan-status');
  const result = document.getElementById('staff-attendance-scan-result');
  const csrfToken = panel.querySelector('[name="csrfmiddlewaretoken"]').value;
  const scanUrl = panel.dataset.scanUrl;
  const canvas = document.createElement('canvas');
  const canvasContext = canvas.getContext('2d', {willReadFrequently: true});

  let stream;
  let scanning = false;

  function showStatus(message, level) {
    status.className = 'alert alert-' + level + ' mb-2';
    status.textContent = message;
  }

  function updateAttendanceRow(data) {
    if (panel.dataset.attendanceDate !== data.date) return;

    const staffCell = document.querySelector(
      '[data-staff-pk="' + data.staff.pk + '"]'
    );
    if (!staffCell) return;

    const row = staffCell.closest('tr');
    const statusSelect = row.querySelector(
      'select[name="status_' + data.staff.pk + '"]'
    );
    if (statusSelect) statusSelect.value = data.status;

    const checkIn = row.querySelector('[data-check-in]');
    const checkOut = row.querySelector('[data-check-out]');
    if (checkIn) checkIn.textContent = data.check_in_time || '-';
    if (checkOut) checkOut.textContent = data.check_out_time || '-';
  }

  function updatePeriodSummary(period, data) {
    if (data.action !== 'check_in') return;

    const row = document.querySelector(
      '[data-' + period + '-summary-pk="' + data.staff.pk + '"]'
    );
    if (!row) return;

    const changes = {};
    if (data.attendance_created) {
      changes.present = 1;
    } else if (data.previous_status !== data.status) {
      changes[data.previous_status] = -1;
      changes[data.status] = 1;
    }

    Object.keys(changes).forEach(function (statusName) {
      if (!statusName) return;
      const cell = row.querySelector(
        '[data-summary-status="' + statusName + '"]'
      );
      if (cell) {
        cell.textContent = Math.max(0, Number(cell.textContent) + changes[statusName]);
      }
    });

    if (data.attendance_created || data.previous_status !== data.status) {
      const total = row.querySelector('[data-summary-total]');
      if (total && data.attendance_created) {
        total.textContent = Number(total.textContent) + 1;
      }
    }
  }

  async function submitScannedCode(code) {
    try {
      const response = await fetch(scanUrl, {
        method: 'POST',
        headers: {
          'Content-Type': 'application/json',
          'X-CSRFToken': csrfToken
        },
        body: JSON.stringify({code: code})
      });
      const data = await response.json();
      if (!response.ok) {
        throw new Error(data.error || 'The QR scan could not be recorded.');
      }

      updateAttendanceRow(data);
      updatePeriodSummary('weekly', data);
      updatePeriodSummary('monthly', data);
      result.textContent = data.staff.name + ' (' + data.staff.staff_id + ')';
      showStatus(data.message, 'success');
    } catch (error) {
      showStatus(error.message || 'The scan request failed. Please try again.', 'danger');
    } finally {
      startButton.disabled = false;
      startButton.textContent = 'Scan next QR';
    }
  }

  async function scanFrame() {
    if (!scanning) return;

    try {
      if (video.readyState >= HTMLMediaElement.HAVE_CURRENT_DATA && video.videoWidth) {
        const scale = Math.min(1, 720 / video.videoWidth);
        const width = Math.round(video.videoWidth * scale);
        const height = Math.round(video.videoHeight * scale);
        if (canvas.width !== width || canvas.height !== height) {
          canvas.width = width;
          canvas.height = height;
        }
        canvasContext.drawImage(video, 0, 0, width, height);
        const imageData = canvasContext.getImageData(0, 0, width, height);
        const decoded = window.jsQR(
          imageData.data,
          imageData.width,
          imageData.height,
          {inversionAttempts: 'dontInvert'}
        );
        if (decoded) {
          scanning = false;
          startButton.disabled = true;
          await submitScannedCode(decoded.data);
          return;
        }
      }
    } catch (error) {
      scanning = false;
      startButton.disabled = false;
      showStatus('QR reading failed: ' + error.message, 'danger');
      return;
    }

    if (scanning) window.setTimeout(scanFrame, 180);
  }

  async function startCamera() {
    try {
      if (!stream) {
        stream = await navigator.mediaDevices.getUserMedia({
          video: {facingMode: 'environment'},
          audio: false
        });
        video.srcObject = stream;
        video.hidden = false;
        await video.play();
        stopButton.disabled = false;
      }

      scanning = true;
      startButton.disabled = true;
      showStatus('Camera ready. Hold a staff QR in front of the camera.', 'info');
      window.requestAnimationFrame(scanFrame);
    } catch (error) {
      startButton.disabled = false;
      showStatus('Could not start the camera: ' + error.message, 'danger');
    }
  }

  function stopCamera() {
    scanning = false;
    if (stream) {
      stream.getTracks().forEach(function (track) {
        track.stop();
      });
      stream = null;
    }
    video.srcObject = null;
    video.hidden = true;
    startButton.disabled = false;
    startButton.textContent = 'Start camera';
    stopButton.disabled = true;
    showStatus('Camera stopped.', 'secondary');
  }

  async function initializeScanner() {
    if (!window.isSecureContext) {
      startButton.disabled = true;
      showStatus('Camera scanning requires localhost or a secure HTTPS address.', 'warning');
      return;
    }
    if (typeof window.jsQR !== 'function') {
      startButton.disabled = true;
      showStatus('QR decoder did not load. Refresh the page and try again.', 'warning');
      return;
    }
    if (!canvasContext) {
      startButton.disabled = true;
      showStatus('This browser cannot prepare camera frames for QR scanning.', 'warning');
      return;
    }
    if (!navigator.mediaDevices || !navigator.mediaDevices.getUserMedia) {
      startButton.disabled = true;
      showStatus('This browser does not provide camera access. Use a recent browser.', 'warning');
      return;
    }
  }

  startButton.addEventListener('click', startCamera);
  stopButton.addEventListener('click', stopCamera);
  window.addEventListener('beforeunload', stopCamera);
  initializeScanner();
});

(() => {
    "use strict";

    const config = window.GRAD_PARTY_CONFIG || {};
    const form = document.getElementById("rsvp-form");
    const fieldset = document.getElementById("invite-fields");
    const inviteStatus = document.getElementById("invite-status");
    const personalGreeting = document.getElementById("personal-greeting");
    const locationStatus = document.getElementById("location-status");
    const locationLabel = document.getElementById("event-location");
    const locationDetail = document.getElementById("location-detail");
    const attendance = document.getElementById("attendance");
    const partySizeField = document.getElementById("party-size-field");
    const partySize = document.getElementById("party-size");
    const attendingOptions = document.getElementById("attending-options");
    const musicRequestsOptIn = document.getElementById("music-requests-opt-in");
    const musicRequestFields = document.getElementById("music-request-fields");
    const musicRequestList = document.getElementById("music-request-list");
    const addMusicRequestButton = document.getElementById("add-music-request");
    const submitButton = document.getElementById("submit-rsvp");
    const confirmation = document.getElementById("rsvp-confirmation");
    const editRsvpButton = document.getElementById("edit-rsvp");
    const saveDateButton = document.getElementById("save-the-date");
    const recoveryForm = document.getElementById("recovery-form");
    const recoveryEmail = document.getElementById("recovery-email");
    const recoveryButton = document.getElementById("submit-recovery");
    const recoveryStatus = document.getElementById("recovery-status");
    const pageViews = Array.from(document.querySelectorAll(".page-view"));
    const pageViewIds = new Set(pageViews.map((view) => view.id));
    const apiBaseUrl = getApiBaseUrl(config.apiBaseUrl);
    const initialHash = window.location.hash.slice(1);
    const fragment = new URLSearchParams(initialHash);
    const inviteToken = fragment.get("invite") || "";
    const accessToken = fragment.get("access") || "";
    const verificationToken = fragment.get("verify-email") || "";
    let rsvpId = fragment.get("rsvpId") || "";
    let nextMusicRequestId = 0;
    const MAX_MUSIC_REQUESTS = 3;
    const MAX_SONG_NAME_LENGTH = 150;
    const MAX_ARTIST_NAME_LENGTH = 120;
    const hasCredentialFragment = Boolean(inviteToken || accessToken || verificationToken);
    if (hasCredentialFragment) {
        window.history.replaceState(
            null,
            document.title,
            `${window.location.pathname}${window.location.search}`
        );
    }

    function showPage(pageId, updateHistory = true) {
        const target = pageViewIds.has(pageId) ? pageId : "home-view";
        for (const view of pageViews) {
            view.hidden = view.id !== target;
        }
        if (updateHistory && window.location.hash !== `#${target}`) {
            window.history.pushState({ pageId: target }, "", `#${target}`);
        }
        window.scrollTo({ top: 0, behavior: "auto" });
        const heading = document.querySelector(`#${target} h1, #${target} h2`);
        heading?.focus({ preventScroll: true });
    }

    function pageFromHash() {
        const pageId = window.location.hash.slice(1);
        return pageViewIds.has(pageId) ? pageId : "home-view";
    }

    document.addEventListener("click", (event) => {
        const link = event.target.closest("[data-page-link]");
        if (!link || event.defaultPrevented || event.button !== 0 || event.metaKey ||
            event.ctrlKey || event.shiftKey || event.altKey) {
            return;
        }
        const pageId = link.getAttribute("href")?.slice(1);
        if (!pageId || !pageViewIds.has(pageId)) {
            return;
        }
        event.preventDefault();
        showPage(pageId);
    });

    window.addEventListener("popstate", () => showPage(pageFromHash(), false));

    function getApiBaseUrl(value) {
        if (typeof value !== "string" || !value.trim()) {
            return "";
        }
        try {
            const url = new URL(value);
            const isLocalDevelopment =
                url.protocol === "http:" &&
                (url.hostname === "localhost" || url.hostname === "127.0.0.1");
            if (
                (!isLocalDevelopment && url.protocol !== "https:") ||
                url.username ||
                url.password ||
                url.search ||
                url.hash
            ) {
                return "";
            }
            return url.href.replace(/\/+$/, "");
        } catch {
            return "";
        }
    }

    function setStatus(element, message, state = "") {
        element.textContent = message;
        if (state) {
            element.dataset.state = state;
        } else {
            delete element.dataset.state;
        }
    }

    function validateRsvpForm() {
        const name = document.getElementById("guest-name");
        const email = document.getElementById("guest-email");
        const selectedAttendance = attendance.value;
        const count = partySize.valueAsNumber;
        name.setCustomValidity(name.value.trim() ? "" : "Enter your name.");
        email.value = email.value.trim();
        partySize.setCustomValidity(
            selectedAttendance !== "attending" ||
                (Number.isInteger(count) && count >= Number(partySize.min) && count <= Number(partySize.max))
                ? ""
                : `Enter a whole number from ${partySize.min} to ${partySize.max}.`
        );
        const wantsMusicRequests =
            attendance.value === "attending" && musicRequestsOptIn.value === "yes";
        const musicRows = Array.from(musicRequestList.children);
        musicRequestsOptIn.setCustomValidity(
            wantsMusicRequests && musicRows.length === 0
                ? "Add at least one complete song request or choose No."
                : ""
        );
        for (const row of musicRows) {
            const songName = row.querySelector("[data-song-name]");
            const artist = row.querySelector("[data-song-artist]");
            songName.value = songName.value.trim();
            artist.value = artist.value.trim();
            songName.setCustomValidity(
                !wantsMusicRequests || songName.value
                    ? ""
                    : "Enter the song name or cancel this request."
            );
            artist.setCustomValidity(
                !wantsMusicRequests || artist.value
                    ? ""
                    : "Enter the artist or cancel this request."
            );
        }
        return form.reportValidity();
    }

    function addMusicRequest(request = {}) {
        if (musicRequestList.children.length >= MAX_MUSIC_REQUESTS) {
            return;
        }
        const rowNumber = ++nextMusicRequestId;
        const row = document.createElement("div");
        row.className = "music-request-row";

        const inputs = document.createElement("div");
        inputs.className = "music-request-inputs";

        const songNameId = `music-song-name-${rowNumber}`;
        const songNameLabel = document.createElement("label");
        songNameLabel.htmlFor = songNameId;
        songNameLabel.textContent = "Song name";
        const songNameInput = document.createElement("input");
        songNameInput.id = songNameId;
        songNameInput.type = "text";
        songNameInput.maxLength = MAX_SONG_NAME_LENGTH;
        songNameInput.autocomplete = "off";
        songNameInput.required = true;
        songNameInput.dataset.songName = "";
        songNameInput.value = typeof request.songName === "string" ? request.songName : "";

        const artistId = `music-song-artist-${rowNumber}`;
        const artistLabel = document.createElement("label");
        artistLabel.htmlFor = artistId;
        artistLabel.textContent = "By artist";
        const artistInput = document.createElement("input");
        artistInput.id = artistId;
        artistInput.type = "text";
        artistInput.maxLength = MAX_ARTIST_NAME_LENGTH;
        artistInput.autocomplete = "off";
        artistInput.required = true;
        artistInput.dataset.songArtist = "";
        artistInput.value = typeof request.artist === "string" ? request.artist : "";

        inputs.append(songNameLabel, songNameInput, artistLabel, artistInput);

        const cancelButton = document.createElement("button");
        cancelButton.className = "music-request-cancel";
        cancelButton.type = "button";
        cancelButton.textContent = "Cancel";
        cancelButton.setAttribute("aria-label", `Cancel song request ${rowNumber}`);
        cancelButton.addEventListener("click", () => {
            row.remove();
            updateMusicRequestControls();
        });

        row.append(inputs, cancelButton);
        musicRequestList.append(row);
        updateMusicRequestControls();
    }

    function updateMusicRequestControls() {
        const attending = attendance.value === "attending";
        const enabled = attending && musicRequestsOptIn.value === "yes";
        musicRequestFields.hidden = !enabled;
        musicRequestsOptIn.disabled = !attending;
        addMusicRequestButton.disabled =
            !enabled || musicRequestList.children.length >= MAX_MUSIC_REQUESTS;
        for (const input of musicRequestList.querySelectorAll("input")) {
            input.disabled = !enabled;
            input.required = enabled;
        }
        for (const button of musicRequestList.querySelectorAll("button")) {
            button.disabled = !enabled;
        }
    }

    function loadMusicRequests(enabled, requests) {
        musicRequestList.replaceChildren();
        const validRequests = Array.isArray(requests)
            ? requests
                .filter((request) =>
                    request &&
                    typeof request.songName === "string" &&
                    typeof request.artist === "string"
                )
                .slice(0, MAX_MUSIC_REQUESTS)
            : [];
        musicRequestsOptIn.value = enabled && validRequests.length > 0 ? "yes" : "no";
        if (musicRequestsOptIn.value === "yes") {
            for (const request of validRequests) {
                addMusicRequest(request);
            }
        }
        updateMusicRequestControls();
    }

    function currentMusicRequests() {
        if (musicRequestsOptIn.value !== "yes") {
            return [];
        }
        return Array.from(musicRequestList.children, (row) => ({
            songName: row.querySelector("[data-song-name]").value.trim(),
            artist: row.querySelector("[data-song-artist]").value.trim()
        }));
    }

    function updatePartySizeVisibility() {
        const attending = attendance.value === "attending";
        partySizeField.hidden = !attending;
        partySize.required = attending;
        partySize.disabled = !attending;
        attendingOptions.hidden = !attending;
        for (const control of attendingOptions.querySelectorAll("textarea, select, input, button")) {
            control.disabled = !attending;
        }
        updateMusicRequestControls();
        if (!attending) {
            partySize.value = "0";
        } else if (partySize.value === "0") {
            partySize.value = "1";
        }
    }

    function clearAttendingOptions() {
        document.getElementById("dietary-notes").value = "";
        musicRequestsOptIn.value = "no";
        musicRequestList.replaceChildren();
        updateMusicRequestControls();
    }

    let isInvitee = false;
    let addressReleased = false;

    // 7:00-11:30 p.m. Eastern on Saturday, January 2, 2027 (EST, UTC-5).
    const CALENDAR_EVENT = Object.freeze({
        uid: "grad-party-2027-01-02@resume.jdroche.com",
        start: "20270103T000000Z",
        end: "20270103T043000Z",
        title: "David’s Graduation Celebration",
        description:
            "Celebrating the completion of David’s WGU Master of Science in Computer Science " +
            "(AI and Machine Learning). Good company, a little music, and a reason to raise a glass.\\n\\n" +
            "Attire: Cocktail\\n" +
            "Classy and elevated-—dressy, celebratory looks encouraged."
    });

    function icsText(value) {
        return String(value)
            .replace(/\\/g, "\\\\")
            .replace(/\r?\n/g, "\\n")
            .replace(/([,;])/g, "\\$1");
    }

    function foldIcsLine(line) {
        return Array.from(line.match(/[\s\S]{1,60}/gu) || [""]).map((part, index) =>
            index === 0 ? part : ` ${part}`
        );
    }

    function buildCalendarFile() {
        const stamp = new Date().toISOString().replace(/[-:]/g, "").replace(/\.\d{3}/, "");
        return [
            "BEGIN:VCALENDAR",
            "VERSION:2.0",
            "PRODID:-//JD Roche//Graduation Celebration//EN",
            "CALSCALE:GREGORIAN",
            "METHOD:PUBLISH",
            "BEGIN:VEVENT",
            `UID:${CALENDAR_EVENT.uid}`,
            `DTSTAMP:${stamp}`,
            `DTSTART:${CALENDAR_EVENT.start}`,
            `DTEND:${CALENDAR_EVENT.end}`,
            `SUMMARY:${icsText(CALENDAR_EVENT.title)}`,
            `DESCRIPTION:${icsText(CALENDAR_EVENT.description)}`,
            `LOCATION:${icsText(locationLabel.textContent.trim())}`,
            "END:VEVENT",
            "END:VCALENDAR"
        ].flatMap(foldIcsLine).join("\r\n") + "\r\n";
    }

    function saveTheDate() {
        const blob = new Blob([buildCalendarFile()], { type: "text/calendar;charset=utf-8" });
        const url = URL.createObjectURL(blob);
        const link = document.createElement("a");
        link.href = url;
        link.download = "graduation-celebration.ics";
        document.body.append(link);
        link.click();
        link.remove();
        setTimeout(() => URL.revokeObjectURL(url), 1000);
    }

    function showConfirmation({ reply, size, songCount }) {
        const attending = reply === "attending";
        document.getElementById("confirmation-heading").textContent = attending
            ? "See you there!"
            : "Thank you for letting me know.";
        document.getElementById("summary-reply").textContent = attending
            ? "Joyfully, yes"
            : "I’m sorry to miss it";
        saveDateButton.hidden = !attending;
        document.getElementById("summary-party-row").hidden = !attending;
        document.getElementById("summary-party").textContent = String(size);
        document.getElementById("summary-songs-row").hidden = !(attending && songCount > 0);
        document.getElementById("summary-songs").textContent =
            `${songCount} request${songCount === 1 ? "" : "s"}`;
        form.hidden = true;
        confirmation.hidden = false;
        confirmation.focus();
    }

    function showForm() {
        confirmation.hidden = true;
        form.hidden = false;
        setStatus(inviteStatus, "Update your reply below, then choose “Update my RSVP”.");
        document.getElementById("guest-name").focus();
    }

    function updateLocationDetail() {
        // Show the "exact location will be shared…" note only to validated invitees,
        // and only until the full address is released.
        locationDetail.hidden = !(isInvitee && !addressReleased);
    }

    async function loadVenue() {
        if (!apiBaseUrl) {
            setStatus(locationStatus, "");
            return;
        }
        try {
            const response = await fetch(`${apiBaseUrl}/venue`, {
                method: "GET",
                headers: { Accept: "application/json" },
                cache: "no-store"
            });
            if (!response.ok) {
                throw new Error("Venue request failed.");
            }
            const result = await response.json();
            if (typeof result.location !== "string" || !result.location.trim()) {
                throw new Error("Venue response was incomplete.");
            }
            // Public endpoint: city only. Don't overwrite an invitee's full address
            // if the authenticated RSVP request finished first.
            if (!isInvitee) {
                locationLabel.textContent = result.location;
            }
            setStatus(locationStatus, "");
        } catch {
            setStatus(
                locationStatus,
                "We couldn't load the latest location details. Please check back soon.",
                "error"
            );
        }
    }

    async function loadRsvp() {
        if (!inviteToken && !accessToken) {
            return false;
        }
        if (!apiBaseUrl) {
            setStatus(
                inviteStatus,
                "The secure RSVP service is not connected yet. Your invitation is valid, but replies will be available after the host finishes setup.",
                "error"
            );
            return false;
        }
        if (!rsvpId) {
            if (inviteToken) {
                fieldset.disabled = false;
                setStatus(inviteStatus, "Your invitation is ready. Complete and submit the form below.");
                return true;
            }
            setStatus(inviteStatus, "This recovery link is incomplete. Please request a new one.", "error");
            return false;
        }
        try {
            const response = await fetch(
                `${apiBaseUrl}/rsvps/${encodeURIComponent(rsvpId)}`,
                {
                    method: "GET",
                    headers: {
                        Accept: "application/json",
                        Authorization: `Bearer ${inviteToken || accessToken}`
                    },
                    cache: "no-store"
                }
            );
            const result = await response.json();
            if (!response.ok) {
                throw new Error(
                    typeof result.error === "string"
                        ? result.error
                        : "We couldn't load your RSVP. Please try again."
                );
            }

            rsvpId = result.rsvpId;
            isInvitee = true; // the API accepted the invitation/recovery token
            addressReleased = result.fullAddressReleased === true;
            if (typeof result.location === "string" && result.location.trim()) {
                locationLabel.textContent = result.location;
            }
            updateLocationDetail();
            document.getElementById("guest-name").value = result.name || "";
            if (inviteToken && typeof result.name === "string" && result.name.trim()) {
                personalGreeting.textContent = `Hi, ${result.name.trim().split(/\s+/)[0]}!`;
                personalGreeting.hidden = false;
            }
            document.getElementById("guest-email").value =
                result.pendingEmail || result.email || "";
            attendance.value = result.attendance || "";
            partySize.max = String(Math.min(6, Number(result.maxPartySize) || 1));
            partySize.value = String(result.partySize || 1);
            document.getElementById("dietary-notes").value = result.dietaryNotes || "";
            loadMusicRequests(
                result.musicRequestsOptIn === true,
                result.musicRequests
            );
            fieldset.disabled = false;
            updatePartySizeVisibility();
            let loadedMessage = result.saved
                ? "Your saved RSVP is ready to review or update."
                : "Your invitation is ready. Please send your reply below by December 23rd.";
            if (result.pendingEmail && result.emailVerificationPending) {
                loadedMessage =
                    "Your RSVP is saved. Verify the new email using the link we sent; your current verified email remains active until then.";
            } else if (result.pendingEmail) {
                loadedMessage =
                    "Your previous email verification link expired. Submit your RSVP to request a fresh link.";
            }
            setStatus(
                inviteStatus,
                loadedMessage
            );
            submitButton.textContent = result.saved ? "Update my RSVP" : "Send my RSVP";
            if (result.saved) {
                showConfirmation({
                    reply: result.attendance,
                    size: Number(result.partySize) || 0,
                    songCount: result.musicRequestsOptIn === true && Array.isArray(result.musicRequests)
                        ? result.musicRequests.length
                        : 0
                });
            }
            return true;
        } catch (error) {
            setStatus(
                inviteStatus,
                error instanceof Error ? error.message : "We couldn't load your RSVP.",
                "error"
            );
            return false;
        }
    }

    async function verifyEmail() {
        showPage("rsvp-view", false);
        if (!apiBaseUrl) {
            setStatus(inviteStatus, "Email verification is not available yet. Please try again later.", "error");
            return;
        }
        try {
            const response = await fetch(`${apiBaseUrl}/rsvps/verify-email`, {
                method: "POST",
                headers: {
                    Accept: "application/json",
                    "Content-Type": "application/json"
                },
                body: JSON.stringify({ verificationToken }),
                cache: "no-store"
            });
            const result = await response.json();
            if (!response.ok) {
                throw new Error(
                    typeof result.error === "string"
                        ? result.error
                        : "We couldn't verify this email. Please try again."
                );
            }
            const confirmation = {
                sent: " Your RSVP confirmation has been emailed to you.",
                recently_sent: " Your confirmation email was sent recently.",
                pending: " Your RSVP confirmation is being processed.",
                failed: "Your email is verified, but we couldn't send the RSVP confirmation. You can try updating your RSVP later.",
                not_confirmed: "Your email is verified, but we couldn't confirm delivery of the RSVP email.",
                verification_required: "Your address is verified."
            }[result.confirmationEmail] || "Your address is verified.";
            setStatus(
                inviteStatus,
                `${confirmation} You can now retrieve your saved RSVP using this email address.`,
                result.confirmationEmail === "failed" || result.confirmationEmail === "not_confirmed"
                    ? "error"
                    : "success"
            );
        } catch (error) {
            setStatus(
                inviteStatus,
                error instanceof Error ? error.message : "We couldn't verify this email.",
                "error"
            );
        }
    }

    async function requestRecovery(event) {
        event.preventDefault();
        recoveryEmail.value = recoveryEmail.value.trim();
        if (!apiBaseUrl || !recoveryForm.reportValidity()) {
            if (!apiBaseUrl) {
                setStatus(recoveryStatus, "Recovery is not available yet. Please try again later.", "error");
            }
            return;
        }
        recoveryButton.disabled = true;
        setStatus(recoveryStatus, "Checking for your invitation…");
        try {
            const response = await fetch(`${apiBaseUrl}/rsvp-recovery`, {
                method: "POST",
                headers: {
                    Accept: "application/json",
                    "Content-Type": "application/json"
                },
                body: JSON.stringify({ email: recoveryEmail.value.trim() }),
                cache: "no-store"
            });
            const result = await response.json();
            if (!response.ok) {
                throw new Error(
                    typeof result.error === "string"
                        ? result.error
                        : "Recovery is temporarily unavailable. Please try again later."
                );
            }
            setStatus(recoveryStatus, result.message, "success");
        } catch (error) {
            setStatus(
                recoveryStatus,
                error instanceof Error ? error.message : "Recovery is temporarily unavailable.",
                "error"
            );
        } finally {
            recoveryButton.disabled = false;
        }
    }

    function allowedGiftLink(platform, value) {
        if (typeof value !== "string" || !value) {
            return "";
        }
        try {
            const url = new URL(value);
            if (url.protocol !== "https:" || url.username || url.password) {
                return "";
            }
            const host = url.hostname.toLowerCase();
            const hosts = {
                Venmo: ["venmo.com", "www.venmo.com"],
                "Cash App": ["cash.app", "www.cash.app"],
                Zelle: ["zellepay.com", "www.zellepay.com"]
            };
            if (!hosts[platform]?.includes(host)) {
                return "";
            }
            return url.href;
        } catch {
            return "";
        }
    }

    function allowedQrImage(value) {
        if (
            typeof value !== "string" ||
            !/^\.\/gift-qr\/[A-Za-z0-9._-]+\.(?:svg|png|jpe?g|webp)$/i.test(value)
        ) {
            return "";
        }
        return value;
    }

    function renderGiftOptions() {
        const options = Array.isArray(config.giftOptions) ? config.giftOptions : [];
        const container = document.getElementById("gift-options");
        const placeholder = document.getElementById("gift-placeholder");
        const supportedPlatforms = new Set(["Venmo", "Cash App", "Zelle"]);
        let count = 0;

        for (const option of options) {
            if (
                !option ||
                !supportedPlatforms.has(option.platform) ||
                typeof option.recipient !== "string" ||
                !option.recipient.trim()
            ) {
                continue;
            }
            const link = allowedGiftLink(option.platform, option.url);
            const qrImage = allowedQrImage(option.qrImage);
            if (!link && !qrImage) {
                continue;
            }

            const card = document.createElement("article");
            card.className = "gift-card";
            const heading = document.createElement("h3");
            heading.textContent = option.platform;
            const recipient = document.createElement("p");
            recipient.className = "gift-recipient";
            recipient.textContent = option.recipient.trim();
            const actionSlot = document.createElement("div");
            actionSlot.className = "gift-action-slot";

            if (link) {
                const anchor = document.createElement("a");
                anchor.className = "gift-link";
                anchor.href = link;
                anchor.target = "_blank";
                anchor.rel = "noopener noreferrer";
                anchor.textContent = `Open ${option.platform}`;
                actionSlot.append(anchor);
            }
            card.append(heading, recipient, actionSlot);
            if (qrImage) {
                const image = document.createElement("img");
                image.className = "gift-qr";
                image.src = qrImage;
                image.alt = `${option.platform} payment QR code for ${option.recipient.trim()}`;
                image.loading = "lazy";
                image.decoding = "async";
                card.append(image);
            }
            container.append(card);
            count += 1;
        }

        placeholder.hidden = count > 0;
    }

    async function submitRsvp(event) {
        event.preventDefault();
        if (!apiBaseUrl) {
            setStatus(
                inviteStatus,
                "The RSVP form is not available yet. Please check back soon or contact me directly.",
                "error"
            );
            return;
        }
        if (!inviteToken && !(accessToken && rsvpId)) {
            setStatus(
                inviteStatus,
                "Open your personal invitation or recovery link to access the RSVP form.",
                "error"
            );
            return;
        }
        if (!validateRsvpForm()) {
            return;
        }

        const payload = {
            name: document.getElementById("guest-name").value.trim(),
            email: document.getElementById("guest-email").value.trim(),
            attendance: attendance.value,
            partySize: attendance.value === "attending" ? Number(partySize.value) : 0,
            dietaryNotes: attendance.value === "attending"
                ? document.getElementById("dietary-notes").value.trim()
                : "",
            musicRequestsOptIn:
                attendance.value === "attending" && musicRequestsOptIn.value === "yes",
            musicRequests:
                attendance.value === "attending" ? currentMusicRequests() : []
        };
        const usingRecovery = !inviteToken && Boolean(accessToken);
        const url = usingRecovery
            ? `${apiBaseUrl}/rsvps/${encodeURIComponent(rsvpId)}`
            : `${apiBaseUrl}/rsvps`;
        const headers = {
            Accept: "application/json",
            "Content-Type": "application/json"
        };
        if (usingRecovery) {
            headers.Authorization = `Bearer ${accessToken}`;
        } else {
            payload.inviteToken = inviteToken;
        }
        submitButton.disabled = true;
        setStatus(inviteStatus, "Saving your reply…");

        try {
            const response = await fetch(url, {
                method: usingRecovery ? "PUT" : "POST",
                headers,
                body: JSON.stringify(payload),
                cache: "no-store"
            });
            const result = await response.json();
            if (!response.ok) {
                throw new Error(
                    typeof result.error === "string"
                        ? result.error
                        : "We couldn't save your RSVP. Please try again."
                );
            }

            rsvpId = result.rsvpId || rsvpId;
            const confirmationNote = {
                sent: " We also sent an RSVP confirmation to your current verified email.",
                recently_sent: " Your RSVP confirmation was sent recently; please check your inbox.",
                pending: " The confirmation email is being processed; please check your inbox shortly.",
                verification_required: " We'll send the RSVP confirmation after you verify this email address."
            }[result.confirmationEmail] ||
                " We couldn't confirm delivery of the RSVP confirmation to your current verified email.";
            const verifiedEmailState = result.emailVerified
                ? "Your currently verified email remains active."
                : "No email address is verified yet, so confirmations and recovery will work after you verify this one.";
            if (result.emailUpdate === "sent") {
                setStatus(
                    inviteStatus,
                    (result.emailVerified
                        ? "Your RSVP is saved. We sent a verification link to the new email; future confirmations will go there after you verify it. Your current verified email remains active until then."
                        : "Your RSVP is saved. We sent a verification link to your email address. Verify it to enable RSVP confirmations and email recovery.") +
                    confirmationNote,
                    "success"
                );
            } else if (result.emailUpdate === "pending") {
                setStatus(
                    inviteStatus,
                    `Your RSVP is saved. Please use the verification link sent to your email. ${verifiedEmailState}` +
                    confirmationNote,
                    "success"
                );
            } else if (result.emailUpdate === "rate_limited") {
                setStatus(
                    inviteStatus,
                    `Your RSVP is saved, but please wait before requesting another verification email. ${verifiedEmailState}` +
                    confirmationNote,
                    "success"
                );
            } else if (result.emailUpdate === "failed") {
                setStatus(
                    inviteStatus,
                    `Your RSVP is saved, but we couldn't send the email verification link. ${verifiedEmailState} Please try again later.` +
                    confirmationNote,
                    "success"
                );
            } else if (result.confirmationEmail === "sent") {
                setStatus(
                    inviteStatus,
                    "Your RSVP is saved. A confirmation was sent to your verified email address.",
                    "success"
                );
            } else if (result.confirmationEmail === "recently_sent") {
                setStatus(
                    inviteStatus,
                    "Your RSVP is saved. A confirmation email was sent recently; please check your inbox.",
                    "success"
                );
            } else if (result.confirmationEmail === "pending") {
                setStatus(
                    inviteStatus,
                    "Your RSVP is saved. The confirmation email is being processed; please check your inbox shortly.",
                    "success"
                );
            } else {
                setStatus(
                    inviteStatus,
                    "Your RSVP is saved, but we couldn't confirm the email. Please contact me if you need a confirmation.",
                    "success"
                );
            }
            if (payload.musicRequestsOptIn) {
                const count = payload.musicRequests.length;
                setStatus(
                    inviteStatus,
                    `${inviteStatus.textContent} Saved ${count} song request${count === 1 ? "" : "s"} with your RSVP.`,
                    "success"
                );
            }
            submitButton.textContent = "Update my RSVP";
            showConfirmation({
                reply: payload.attendance,
                size: payload.partySize,
                songCount: payload.musicRequestsOptIn ? payload.musicRequests.length : 0
            });
        } catch (error) {
            setStatus(
                inviteStatus,
                error instanceof Error ? error.message : "We couldn't save your RSVP. Please try again.",
                "error"
            );
        } finally {
            submitButton.disabled = false;
        }
    }

    attendance.addEventListener("change", () => {
        const attending = attendance.value === "attending";
        updatePartySizeVisibility();
        if (!attending) {
            clearAttendingOptions();
        }
    });
    musicRequestsOptIn.addEventListener("change", () => {
        if (musicRequestsOptIn.value === "yes" && musicRequestList.children.length === 0) {
            addMusicRequest();
        } else if (musicRequestsOptIn.value === "no") {
            musicRequestList.replaceChildren();
        }
        updateMusicRequestControls();
    });
    addMusicRequestButton.addEventListener("click", () => addMusicRequest());
    editRsvpButton.addEventListener("click", showForm);
    saveDateButton.addEventListener("click", saveTheDate);
    form.addEventListener("submit", (event) => {
        submitRsvp(event).catch(() => {
            submitButton.disabled = false;
            setStatus(inviteStatus, "We couldn't save your RSVP. Please try again.", "error");
        });
    });
    recoveryForm.addEventListener("submit", (event) => {
        requestRecovery(event).catch(() => {
            recoveryButton.disabled = false;
            setStatus(recoveryStatus, "Recovery is temporarily unavailable. Please try again later.", "error");
        });
    });
    renderGiftOptions();
    updatePartySizeVisibility();

    if (verificationToken) {
        showPage("rsvp-view", false);
        setStatus(inviteStatus, "Verifying your email…");
        verifyEmail().catch(() => {
            setStatus(inviteStatus, "We couldn't verify this email. Please try again.", "error");
        });
    } else if (inviteToken) {
        showPage("home-view", false);
        loadRsvp().catch(() => {
            setStatus(inviteStatus, "We couldn't load your RSVP. Please try again.", "error");
        });
    } else if (accessToken) {
        showPage("rsvp-view", false);
        loadRsvp().catch(() => {
            setStatus(inviteStatus, "We couldn't load your RSVP. Please try again.", "error");
        });
    } else {
        const requestedPage = pageFromHash();
        showPage(requestedPage, false);
        setStatus(
            inviteStatus,
            apiBaseUrl
                ? "Open your personal invitation link to submit or update a reply. Retrieve a previously saved RSVP using its verified email."
                : "The secure RSVP service is not connected yet. RSVP and recovery will be available after the host completes setup.",
            apiBaseUrl ? "" : "error"
        );
    }

    loadVenue().catch(() => {
        setStatus(locationStatus, "We couldn't load the latest location details. Please check back soon.", "error");
    });
})();

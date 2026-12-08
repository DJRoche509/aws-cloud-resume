function handler(event) {
    var request = event.request;
    if (request.uri === "/grad-party") {
        return {
            statusCode: 301,
            statusDescription: "Moved Permanently",
            headers: {
                location: { value: "/grad-party/" }
            }
        };
    }
    if (request.uri === "/grad-party/") {
        request.uri = "/grad-party/index.html";
    }
    return request;
}
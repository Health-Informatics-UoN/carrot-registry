// "/" is the Registry's home page. App Service polls it as the web app's
// health check, so it must stay cheap: it makes no API calls.
export { default } from "./registry/page";

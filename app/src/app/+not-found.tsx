import { Redirect } from 'expo-router';

/** A link this version has no screen for leads to where he left off. */
export default function NotFound() {
  return <Redirect href="/" />;
}

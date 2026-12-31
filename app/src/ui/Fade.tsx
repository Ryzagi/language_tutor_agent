import { StyleSheet, View } from 'react-native';

/** Stands on the upper edge of what stays at the bottom: the text that scrolls under it fades instead of being cut. */
export const Fade = ({ ground }: { ground: string }) => <View style={[styles.fade, { backgroundImage: `linear-gradient(to top, ${ground}, ${ground}00)` }]} />;

const styles = StyleSheet.create({ fade: { position: 'absolute', left: 0, right: 0, top: -20, height: 20, pointerEvents: 'none' } });

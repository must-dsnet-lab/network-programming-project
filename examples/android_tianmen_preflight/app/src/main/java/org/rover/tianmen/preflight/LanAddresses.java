package org.rover.tianmen.preflight;

import android.content.BroadcastReceiver;
import android.content.Context;
import android.content.Intent;
import android.content.IntentFilter;
import android.net.ConnectivityManager;
import android.net.LinkAddress;
import android.net.LinkProperties;
import android.net.Network;
import android.net.NetworkCapabilities;
import android.net.NetworkRequest;
import android.net.wifi.WifiManager;
import android.os.Build;

import java.net.Inet4Address;
import java.net.InetAddress;
import java.util.ArrayList;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Map;

final class LanAddresses {
    private boolean wifiTurningOff;

    Runnable observe(Context context, Runnable changed) {
        ConnectivityManager manager = context.getSystemService(ConnectivityManager.class);
        if (manager == null) return () -> {};
        NetworkRequest request = new NetworkRequest.Builder()
                .addTransportType(NetworkCapabilities.TRANSPORT_WIFI)
                .addTransportType(NetworkCapabilities.TRANSPORT_ETHERNET)
                .build();
        ConnectivityManager.NetworkCallback callback = new ConnectivityManager.NetworkCallback() {
            @Override public void onAvailable(Network network) { changed.run(); }
            @Override public void onLost(Network network) { changed.run(); }
            @Override public void onLinkPropertiesChanged(Network network, LinkProperties properties) { changed.run(); }
        };
        manager.registerNetworkCallback(request, callback);
        // During Wi-Fi shutdown Android can still list the old IPv4 address.
        // Do not suspend a room on Ethernet when the radio is switched off.
        BroadcastReceiver wifi = new BroadcastReceiver() {
            @Override public void onReceive(Context source, Intent intent) {
                int state = intent.getIntExtra(WifiManager.EXTRA_WIFI_STATE, WifiManager.WIFI_STATE_UNKNOWN);
                if (state == WifiManager.WIFI_STATE_UNKNOWN) return;
                wifiTurningOff = state != WifiManager.WIFI_STATE_ENABLED;
                changed.run();
            }
        };
        IntentFilter filter = new IntentFilter(WifiManager.WIFI_STATE_CHANGED_ACTION);
        if (Build.VERSION.SDK_INT >= 33) context.registerReceiver(wifi, filter, Context.RECEIVER_NOT_EXPORTED);
        else context.registerReceiver(wifi, filter);
        return () -> {
            manager.unregisterNetworkCallback(callback);
            context.unregisterReceiver(wifi);
        };
    }

    static final class Address {
        final String ip;
        final String label;

        Address(String ip, String transport) {
            this.ip = ip;
            label = transport + " · " + ip;
        }
    }

    List<Address> available(Context context) {
        ConnectivityManager manager = context.getSystemService(ConnectivityManager.class);
        if (manager == null) return new ArrayList<>();
        Map<String, Address> addresses = new LinkedHashMap<>();
        for (Network network : manager.getAllNetworks()) {
            NetworkCapabilities capabilities = manager.getNetworkCapabilities(network);
            if (capabilities == null || capabilities.hasTransport(NetworkCapabilities.TRANSPORT_VPN)) continue;
            boolean wifi = !wifiTurningOff && capabilities.hasTransport(NetworkCapabilities.TRANSPORT_WIFI);
            boolean ethernet = capabilities.hasTransport(NetworkCapabilities.TRANSPORT_ETHERNET);
            if (!wifi && !ethernet) continue;
            LinkProperties properties = manager.getLinkProperties(network);
            if (properties == null) continue;
            for (LinkAddress link : properties.getLinkAddresses()) {
                InetAddress address = link.getAddress();
                if (!(address instanceof Inet4Address) || address.isLoopbackAddress() || address.isLinkLocalAddress()
                        || address.isAnyLocalAddress() || address.isMulticastAddress()) continue;
                String ip = address.getHostAddress();
                addresses.putIfAbsent(ip, new Address(ip, wifi ? "Wi-Fi" : "有线网"));
            }
        }
        return new ArrayList<>(addresses.values());
    }
}

/****************************************************************************
**
** Copyright (C) 2016 The Qt Company Ltd.
** Contact: https://www.qt.io/licensing/
**
** This file is part of the QtWebChannel module of the Qt Toolkit.
**
** $QT_BEGIN_LICENSE:BSD$
** Commercial License Usage
** Licensees holding valid commercial Qt licenses may use this file in
** accordance with the commercial license agreement provided with the
** Software or, alternatively, in accordance with the terms contained in
** a written agreement between you and The Qt Company. For licensing terms
** and conditions see https://www.qt.io/terms-conditions. For further
** information use the contact form at https://www.qt.io/contact-us.
**
** BSD License Usage
** Alternatively, you may use this file under the terms of the BSD license
** as follows:
**
** "Redistribution and use in source and binary forms, with or without
** modification, are permitted provided that the following conditions are
** met:
**   * Redistributions of source code must retain the above copyright
**     notice, this list of conditions and the following disclaimer.
**   * Redistributions in binary form must reproduce the above copyright
**     notice, this list of conditions and the following disclaimer in
**     the documentation and/or other materials provided with the
**     distribution.
**   * Neither the name of The Qt Company Ltd nor the names of its
**     contributors may be used to endorse or promote products derived
**     from this software without specific prior written permission.
**
**
** THIS SOFTWARE IS PROVIDED BY THE COPYRIGHT HOLDERS AND CONTRIBUTORS
** "AS IS" AND ANY EXPRESS OR IMPLIED WARRANTIES, INCLUDING, BUT NOT
** LIMITED TO, THE IMPLIED WARRANTIES OF MERCHANTABILITY AND FITNESS FOR
** A PARTICULAR PURPOSE ARE DISCLAIMED. IN NO EVENT SHALL THE COPYRIGHT
** OWNER OR CONTRIBUTORS BE LIABLE FOR ANY DIRECT, INDIRECT, INCIDENTAL,
** SPECIAL, EXEMPLARY, OR CONSEQUENTIAL DAMAGES (INCLUDING, BUT NOT
** LIMITED TO, PROCUREMENT OF SUBSTITUTE GOODS OR SERVICES; LOSS OF USE,
** DATA, OR PROFITS; OR BUSINESS INTERRUPTION) HOWEVER CAUSED AND ON ANY
** THEORY OF LIABILITY, WHETHER IN CONTRACT, STRICT LIABILITY, OR TORT
** (INCLUDING NEGLIGENCE OR OTHERWISE) ARISING IN ANY WAY OUT OF THE USE
** OF THIS SOFTWARE, EVEN IF ADVISED OF THE POSSIBILITY OF SUCH DAMAGE."
**
** $QT_END_LICENSE$
**
****************************************************************************/

"use strict";

var QWebChannelMessageTypes = {
    signal: 1,
    propertyUpdate: 2,
    init: 3,
    idle: 4,
    debug: 5,
    invokeMethod: 6,
    connectToSignal: 7,
    disconnectFromSignal: 8,
    setProperty: 9,
    response: 10
};

var QWebChannel = function(transport, initCallback)
{
    if (typeof transport !== "object" || typeof transport.send !== "function") {
        console.error("The QWebChannel expects a transport object with a send function and onmessage callback property." +
                      " Given is: transport: " + typeof(transport) + ", transport.send: " + typeof(transport.send));
        return;
    }

    var channel = this;
    this.transport = transport;

    this.send = function(data)
    {
        if (typeof(data) !== "string") {
            data = JSON.stringify(data);
        }
        channel.transport.send(data);
    };

    this.transport.onmessage = function(message)
    {
        var data = message.data;
        if (typeof data === "string") {
            data = JSON.parse(data);
        }
        switch (data.type) {
            case QWebChannelMessageTypes.signal:
                channel.handleSignal(data);
                break;
            case QWebChannelMessageTypes.response:
                channel.handleResponse(data);
                break;
            case QWebChannelMessageTypes.propertyUpdate:
                channel.handlePropertyUpdate(data);
                break;
            default:
                console.error("invalid message received:", message.data);
                break;
        }
    };

    this.execCallbacks = {};
    this.execId = 0;
    this.exec = function(data, callback)
    {
        if (!callback) {
            // if no callback given, still send the ID
            channel.send(data);
            return;
        }
        if (channel.execId === Number.MAX_VALUE) {
            channel.execId = Number.MIN_VALUE;
        }
        if (data.hasOwnProperty("id")) {
            console.error("Cannot exec message with pre-existing id: " + JSON.stringify(data));
            return;
        }
        var id = ++channel.execId;
        this.execCallbacks[id] = callback;
        data.id = id;
        channel.send(data);
    };

    this.objects = {};

    this.handleSignal = function(message)
    {
        var object = channel.objects[message.object];
        if (object) {
            object.signalEmitted(message.signal, message.args);
        } else {
            console.warn("Unhandled signal: " + message.object + "::" + message.signal);
        }
    };

    this.handleResponse = function(message)
    {
        if (!message.hasOwnProperty("id")) {
            console.error("Invalid response message received: ", JSON.stringify(message));
            return;
        }
        var callback = this.execCallbacks[message.id];
        if (callback) {
            delete this.execCallbacks[message.id];
            callback(message.data);
        }
    };

    this.handlePropertyUpdate = function(message)
    {
        for (var i = 0; i < message.data.length; ++i) {
            var data = message.data[i];
            var object = channel.objects[data.object];
            if (object) {
                object.propertyUpdate(data.signals, data.properties);
            } else {
                console.warn("Unhandled property update: " + data.object + "::" + data.signal);
            }
        }
        channel.exec({type: QWebChannelMessageTypes.idle});
    };

    this.debug = function(message)
    {
        channel.send({type: QWebChannelMessageTypes.debug, data: message});
    };

    QWebChannel.createObject = function(name, data, channel) {
        var object = new QObject(name, data, channel);
        channel.objects[name] = object;
        return object;
    };

    channel.exec({type: QWebChannelMessageTypes.init}, function(data) {
        for (var objectName in data) {
            var object = new QObject(objectName, data[objectName], channel);
        }
        // now unwrap properties
        for (var objectName in channel.objects) {
            channel.objects[objectName].unwrapProperties();
        }
        if (initCallback) {
            initCallback(channel);
        }
        channel.exec({type: QWebChannelMessageTypes.idle});
    });
};

function QObject(name, data, webChannel)
{
    this.__id__ = name;
    webChannel.objects[name] = this;

    // List of methods that are signals
    this.__signalNames__ = [];

    // Store raw properties
    this.__data__ = data;

    var object = this;

    // ----------------------------------------------------------------------

    this.unwrapQObject = function(response)
    {
        if (response instanceof Array) {
            // support arrays of objects
            var ret = [];
            for (var i = 0; i < response.length; ++i) {
                ret[i] = object.unwrapQObject(response[i]);
            }
            return ret;
        }
        if (!response
            || !response["id"]
            || !response["data"]) {
            return response;
        }

        var objectId = response.id;
        if (webChannel.objects[objectId])
            return webChannel.objects[objectId];

        return new QObject(objectId, response.data, webChannel);
    };

    this.unwrapProperties = function()
    {
        for (var propertyIdx in object.__data__.properties) {
            var property = object.__data__.properties[propertyIdx];
            object[property[0]] = object.unwrapQObject(property[1]);
        }
    };

    function addSignal(signalData, isProperty)
    {
        var signalName = signalData[0];
        var signalIndex = signalData[1];
        // The bare name and full signature refer to the same Qt signal.
        if (object.__signalNames__[signalIndex] !== undefined) {
            object[signalName] = object[object.__signalNames__[signalIndex]];
            return;
        }
        // Qt transports signal indexes, which are not necessarily contiguous.
        object.__signalNames__[signalIndex] = signalName;

        var signal = function() {
            var args = [];
            for (var i = 0; i < arguments.length; ++i) {
                args.push(arguments[i]);
            }
            object.propertyUpdate(signalIndex, args);
        };

        var connectedMethods = [];

        signal.connect = function(callback) {
            if (typeof callback !== "function") {
                console.error("Bad callback given to connect to signal " + signalName);
                return;
            }
            connectedMethods.push(callback);
            if (!isProperty && connectedMethods.length === 1) {
                webChannel.exec({
                    type: QWebChannelMessageTypes.connectToSignal,
                    object: object.__id__,
                    signal: signalIndex
                });
            }
        };

        signal.disconnect = function(callback) {
            if (typeof callback !== "function") {
                console.error("Bad callback given to disconnect from signal " + signalName);
                return;
            }
            var idx = connectedMethods.indexOf(callback);
            if (idx === -1) {
                console.warn("Cannot find connection of signal " + signalName + " to " + callback.name);
                return;
            }
            connectedMethods.splice(idx, 1);
            if (!isProperty && connectedMethods.length === 0) {
                webChannel.exec({
                    type: QWebChannelMessageTypes.disconnectFromSignal,
                    object: object.__id__,
                    signal: signalIndex
                });
            }
        };

        signal.emit = function() {
            var args = [];
            for (var i = 0; i < arguments.length; ++i) {
                args.push(arguments[i]);
            }
            for (var j = 0; j < connectedMethods.length; ++j) {
                connectedMethods[j].apply(connectedMethods[j], args);
            }
        };

        object[signalName] = signal;
    }

    function addMethod(methodData)
    {
        var methodName = methodData[0];
        var methodIdx = methodData[1];

        object[methodName] = function() {
            var args = [];
            var callback;
            for (var i = 0; i < arguments.length; ++i) {
                if (typeof arguments[i] === "function" && i === (arguments.length - 1)) {
                    callback = arguments[i];
                } else {
                    args.push(arguments[i]);
                }
            }

            webChannel.exec({
                type: QWebChannelMessageTypes.invokeMethod,
                object: object.__id__,
                method: methodIdx,
                args: args
            }, function(response) {
                if (response !== undefined) {
                    var result = object.unwrapQObject(response);
                    if (callback) {
                        (callback)(result);
                    }
                }
            });
        };
    }

    function bindGetterSetter(propertyInfo)
    {
        var propertyIndex = propertyInfo[0];
        var propertyName = propertyInfo[1];
        var notifySignalData = propertyInfo[2];

        var getter = function() {
            return object.__data__.properties[propertyIndex][1];
        };

        var setter = function(value) {
            if (value === undefined) {
                console.warn("Property setter for " + propertyName + " called with undefined value!");
                return;
            }
            object.__data__.properties[propertyIndex][1] = value;
            var data = {
                type: QWebChannelMessageTypes.setProperty,
                object: object.__id__,
                property: propertyIndex,
                value: value
            };
            webChannel.exec(data);
        };

        Object.defineProperty(object, propertyName, {
            configurable: true,
            get: getter,
            set: setter
        });

        if (notifySignalData) {
            addSignal(notifySignalData, true);
        }
    }

    // ----------------------------------------------------------------------

    data.methods.forEach(addMethod);
    data.properties.forEach(bindGetterSetter);
    data.signals.forEach(function(signal) { addSignal(signal, false); });

    this.propertyUpdate = function(signals, propertyMap)
    {
        // update property cache
        for (var propertyIndex in propertyMap) {
            var propertyValue = propertyMap[propertyIndex];
            object.__data__.properties[propertyIndex][1] = propertyValue;
        }

        for (var signalName in signals) {
            // Invoke all connected methods
            var signal = object[object.__signalNames__[signalName] || signalName];
            if (signal) {
                signal.emit.apply(signal, signals[signalName]);
            }
        }
    };

    this.signalEmitted = function(signalName, signalArgs)
    {
        var signal = object[object.__signalNames__[signalName] || signalName];
        if (signal) {
            signal.emit.apply(signal, signalArgs);
        }
    };
}
